"""RARR-style claim recovery (M6 exploration, default OFF).

RARR (Gao et al. 2023, arXiv:2210.08726) retrofits attribution after
generation: research each unsupported claim, then revise. Adapted
here, behind TRACEBRIEF_RECOVER=1: claims the verifier dropped or
downgraded get one corrective search query each (at most
MAX_RECOVERY_CLAIMS claims per run), candidate sources are fetched
through the caller's normal FETCH -> CLASSIFY -> EXTRACT path, a
model rewrites the claim against the newly fetched excerpts (or
declines), and the rewrite ships ONLY if the full verifier keeps it
(status "kept"). A downgraded rewrite does not count as recovered
and does not ship: recovery must never become a side door around
the honesty gate. The original dropped/downgraded entry stays in
the brief unless the rewrite is kept, and every step (original
claim, query, search receipts, fetched sources, rewrite, verdict)
is written to the trace.

Whether this is worth its token cost is an empirical question; the
M6 measurement and verdict live in docs/exploration-m6.md. The
switch stays default-off until that verdict says otherwise.
"""

import os

from tracebrief.budget import BudgetExceeded
from tracebrief.extractor import _extract_json_object
from tracebrief.fetcher import search_sources
from tracebrief.models import RateLimited, complete_with_fallback
from tracebrief.verifier import verify_findings

MAX_RECOVERY_CLAIMS = 3
MAX_SOURCES_PER_CLAIM = 2
# Candidate sources that fetch to nothing (junk DOI landing pages,
# empty abstracts) do not count toward the per-claim cap, but total
# processing per claim is still bounded.
MAX_PROCESSED_PER_CLAIM = 4
RECOVERY_MAX_TOKENS = 4096

QUERY_SYSTEM = (
    "You write academic search queries. Given a research topic and "
    "claims whose cited excerpts did not support them, write one "
    "short keyword search query per claim that would find papers "
    "able to support or refute the claim. Queries are keywords, not "
    "sentences."
)

QUERY_PROMPT = """Topic: %s

Claims needing evidence:
%s

Output JSON only, no other text:
{"queries": [{"item": 0, "query": "..."}]}
"""

REWRITE_SYSTEM = (
    "You revise unsupported claims against newly fetched evidence. "
    "Be strict: only rewrite when an excerpt below actually "
    "supports a claim; stay close to the excerpt's wording; never "
    "add numbers, names or qualifiers the excerpt does not contain; "
    "if the evidence contradicts the original claim, rewrite to "
    "what the evidence says; if no excerpt supports any version, "
    "decline."
)

REWRITE_PROMPT = """For each item, decide whether the new excerpts support a revised claim.

Output JSON only, no other text:
{"rewrites": [{"item": 0, "statement": "...", "citation": "source-id:event-id"}]}
Use "statement": null and "citation": null to decline. The citation must be one of the excerpt citations listed for that item (original or new). Prefer the strongest statement an excerpt fully supports; dropping an unsupported qualifier or correcting a number to the excerpt's value is the expected revision.

Items:
%s
"""


def recovery_enabled(env=None):
    env = os.environ if env is None else env
    return env.get("TRACEBRIEF_RECOVER") == "1"


def collect_candidates(verdict, draft_findings,
                       limit=MAX_RECOVERY_CLAIMS):
    """Dropped first, then downgraded, mapped back to their draft
    findings (dropped entries carry only claim + reason). Returns
    candidate dicts: the draft finding plus disposition and reason."""
    by_statement = {}
    for finding in draft_findings:
        by_statement.setdefault(finding.get("statement"), []).append(finding)
    candidates = []
    for item in verdict.get("dropped") or []:
        pool = by_statement.get(item.get("claim")) or []
        finding = pool.pop(0) if pool else {
            "statement": item.get("claim"), "citation": None,
            "excerpt": "", "source_id": None}
        candidates.append(dict(finding, disposition="dropped",
                               reason=item.get("reason", "")))
    for item in verdict.get("downgraded") or []:
        candidates.append(dict(item, disposition="downgraded"))
    return candidates[:limit]


def build_query_prompt(topic, candidates):
    lines = []
    for i, cand in enumerate(candidates):
        lines.append("ITEM %d\nCLAIM: %s\nWHY UNSUPPORTED: %s"
                     % (i, cand.get("statement"), cand.get("reason", "")))
    return QUERY_PROMPT % (topic, "\n\n".join(lines))


def parse_queries(text, count):
    """[query-or-None] * count. Unparseable -> all None (recovery
    stops for those claims; it never invents a query)."""
    parsed = _extract_json_object(text or "")
    rows = parsed.get("queries") if isinstance(parsed, dict) else None
    queries = [None] * count
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            idx = row.get("item")
            query = (row.get("query") or "").strip()
            if isinstance(idx, int) and 0 <= idx < count and query:
                queries[idx] = query[:200]
    return queries


def build_rewrite_prompt(items):
    """items: [(candidate, [new events])]."""
    blocks = []
    for i, (cand, new_events) in enumerate(items):
        lines = ["ITEM %d" % i,
                 "ORIGINAL CLAIM: %s" % cand.get("statement"),
                 "WHY UNSUPPORTED: %s" % cand.get("reason", ""),
                 "ORIGINAL EXCERPT (trimming the claim to what this "
                 "supports is a valid revision):",
                 "- [%s] %s" % (cand.get("citation"),
                                 cand.get("excerpt", "")),
                 "NEW EXCERPTS:"]
        for event in new_events:
            lines.append("- [%s:%s] %s"
                         % (event["source_id"], event["event_id"],
                            event.get("excerpt", "")))
        blocks.append("\n".join(lines))
    return REWRITE_PROMPT % "\n\n".join(blocks)


def parse_rewrites(text, count):
    """[{statement, citation} or None] * count."""
    parsed = _extract_json_object(text or "")
    rows = parsed.get("rewrites") if isinstance(parsed, dict) else None
    rewrites = [None] * count
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            idx = row.get("item")
            statement = (row.get("statement") or "").strip()
            citation = (row.get("citation") or "").strip()
            if (isinstance(idx, int) and 0 <= idx < count
                    and statement and citation):
                rewrites[idx] = {"statement": statement,
                                 "citation": citation}
    return rewrites


def _model_call(primary, backup, prompt, system, budget, kill, trace,
                tool, args):
    """One budgeted, traced model call. Returns reply text or None
    (failure is logged, recovery degrades, the run continues)."""
    kill.check(tool)
    budget.check(tool)
    budget.spend_call()
    try:
        result, client_name, fb_notes = complete_with_fallback(
            primary, backup, prompt, system=system,
            max_tokens=RECOVERY_MAX_TOKENS)
    except RateLimited as exc:
        trace.log_ledger(tool + "_failed", str(exc))
        return None
    tokens = (result.get("prompt_tokens", 0)
              + result.get("completion_tokens", 0))
    budget.spend_tokens(tokens)
    trace.log_call(tool, args,
                   {"model": client_name, "fallback_notes": fb_notes},
                   tokens=tokens)
    return result.get("text") or ""


def _norm_statement(statement):
    return " ".join((statement or "").lower().split()).rstrip(".")


def recover_claims(verdict, draft_findings, events, topic, primary,
                   backup, budget, kill, trace, add_source,
                   search_fn=None, max_claims=MAX_RECOVERY_CLAIMS,
                   max_sources_per_claim=MAX_SOURCES_PER_CLAIM):
    """Attempt recovery for dropped/downgraded claims, two stages.

    Stage 1 (revision only): one batched rewrite trimmed to what the
    original excerpt supports. Stage 2 (RARR retrieval) runs only
    for claims stage 1 could not salvage: generate a search query,
    fetch new sources through add_source, rewrite against original +
    new excerpts. The M6 eval showed retrieval contributing nothing
    when revision alone sufficed, so search cost is spent only where
    revision failed.

    add_source(candidate, claim, query) fetches one search candidate
    through the caller's normal source path and returns the list of
    new events it produced ([] when processed but empty, None when
    skipped as a duplicate). `events` is the live event list; the
    callback appends to it.

    Returns (verdict, report). The verdict dict is updated in place:
    a recovered claim leaves dropped/downgraded and joins kept with
    recovery provenance (unless the rewrite duplicates an existing
    kept finding, in which case the original is simply superseded).
    Budget exhaustion or model failure stops recovery and returns
    what was recovered so far; a kill request propagates."""
    search_fn = search_fn or search_sources
    report = {"enabled": True, "attempted": 0, "recovered": 0,
              "outcomes": []}
    candidates = collect_candidates(verdict, draft_findings,
                                    limit=max_claims)
    if not candidates:
        trace.log_ledger("recovery", "no dropped/downgraded claims; "
                                     "nothing to recover")
        return verdict, report
    tokens_before = budget.tokens_used
    calls_before = budget.calls_used
    outcomes = {}
    for cand in candidates:
        outcome = {
            "claim": cand.get("statement"),
            "disposition": cand.get("disposition"),
            "reason": cand.get("reason", ""),
            "query": None,
            "searched": False,
            "sources_added": [],
            "rewrite": None,
            "recovered": False,
            "detail": "",
            "stage": None,
        }
        outcomes[id(cand)] = outcome
        report["outcomes"].append(outcome)
    report["attempted"] = len(candidates)

    def attempt(items, stage):
        """items: (candidate, query, new_events). One batched
        rewrite + full re-verification. Only "kept" ships; a
        downgraded rewrite is not a recovery."""
        if not items:
            return
        text = _model_call(
            primary, backup,
            build_rewrite_prompt([(c, ev) for c, _q, ev in items]),
            REWRITE_SYSTEM, budget, kill, trace,
            "recovery_rewrite_%s" % stage, {"claims": len(items)})
        rewrites = (parse_rewrites(text, len(items))
                    if text is not None else [None] * len(items))
        event_by_citation = {
            "%s:%s" % (e["source_id"], e["event_id"]): e
            for e in events}
        draft = []
        draft_items = []
        for (cand, query, _ev), rewrite in zip(items, rewrites):
            outcome = outcomes[id(cand)]
            if rewrite is None:
                outcome["detail"] = "model declined to rewrite"
                continue
            event = event_by_citation.get(rewrite["citation"])
            if event is None:
                outcome["detail"] = ("rewrite cited unknown event %s"
                                     % rewrite["citation"])
                continue
            outcome["rewrite"] = rewrite
            draft.append({
                "statement": rewrite["statement"],
                "citation": rewrite["citation"],
                "excerpt": event.get("excerpt", ""),
                "source_id": event["source_id"],
                "kind": event.get("kind"),
                "entities": event.get("entities") or [],
                "recovered_from": cand.get("statement"),
                "recovery_query": query,
            })
            draft_items.append((cand, outcome))
        if not draft:
            return
        kill.check("recovery verify")
        budget.check("recovery verify")
        budget.spend_call()
        re_verdict = verify_findings(
            draft, events, primary, backup, budget, kill, trace,
            mock=False)
        trace.log_call(
            "recovery_verify_%s" % stage, {"rewrites": len(draft)},
            {"kept": len(re_verdict["kept"]),
             "dropped": len(re_verdict["dropped"]),
             "downgraded": len(re_verdict["downgraded"]),
             "notes": re_verdict["notes"]},
            tokens=budget.tokens_used)
        kept_by_statement = {}
        for finding in re_verdict["kept"]:
            kept_by_statement.setdefault(
                finding["statement"], []).append(finding)
        existing = {_norm_statement(f.get("statement"))
                    for f in verdict["kept"]}
        for finding, (cand, outcome) in zip(draft, draft_items):
            pool = kept_by_statement.get(finding["statement"]) or []
            if not pool:
                outcome["detail"] = ("rewrite did not pass the "
                                     "verifier as kept")
                continue
            shipped = pool.pop(0)
            outcome["recovered"] = True
            outcome["stage"] = stage
            report["recovered"] += 1
            if cand.get("disposition") == "dropped":
                verdict["dropped"] = [
                    d for d in verdict["dropped"]
                    if d.get("claim") != cand.get("statement")]
            else:
                verdict["downgraded"] = [
                    d for d in verdict["downgraded"]
                    if d.get("statement") != cand.get("statement")]
            if _norm_statement(shipped["statement"]) in existing:
                outcome["detail"] = (
                    "rewrite duplicates an existing kept finding; "
                    "original superseded")
            else:
                outcome["detail"] = ("rewrite kept by verifier "
                                     "(%s)" % stage)
                verdict["kept"].append(shipped)
                existing.add(_norm_statement(shipped["statement"]))

    try:
        # Stage 1: revision against the original excerpt only.
        attempt([(cand, None, []) for cand in candidates],
                "revision")
        remaining = [cand for cand in candidates
                     if not outcomes[id(cand)]["recovered"]]
        if remaining:
            # Stage 2: RARR retrieval for the rest.
            text = _model_call(
                primary, backup,
                build_query_prompt(topic, remaining),
                QUERY_SYSTEM, budget, kill, trace,
                "recovery_queries", {"claims": len(remaining)})
            queries = (parse_queries(text, len(remaining))
                       if text is not None
                       else [None] * len(remaining))
            items = []
            for cand, query in zip(remaining, queries):
                outcome = outcomes[id(cand)]
                outcome["query"] = query
                if not query:
                    outcome["detail"] = "no search query generated"
                    continue
                kill.check("recovery search")
                budget.check("recovery search")
                budget.spend_call()
                found, receipts = search_fn(query)
                outcome["searched"] = True
                trace.log_call(
                    "recovery_search",
                    {"query": query,
                     "claim": cand.get("statement")},
                    {"candidates": [c["ref"] for c in found],
                     "receipts": receipts})
                new_events = []
                processed = 0
                productive = 0
                for cand_source in found:
                    if productive >= max_sources_per_claim:
                        break
                    if processed >= MAX_PROCESSED_PER_CLAIM:
                        break
                    kill.check("recovery fetch")
                    added = add_source(cand_source, cand, query)
                    if added is None:
                        continue
                    processed += 1
                    outcome["sources_added"].append(
                        cand_source["ref"])
                    if added:
                        productive += 1
                        new_events.extend(added)
                items.append((cand, query, new_events))
            attempt(items, "retrieval")
        if report["recovered"]:
            verdict["verdict"] = (
                "pass" if not verdict["dropped"]
                and not verdict["downgraded"] else "partial")
            verdict.setdefault("notes", []).append(
                "recovery: %d of %d attempted claim(s) recovered "
                "and re-verified as kept"
                % (report["recovered"], report["attempted"]))
    except BudgetExceeded as exc:
        trace.log_ledger("recovery_stopped", str(exc))
        for outcome in report["outcomes"]:
            if not outcome["detail"]:
                outcome["detail"] = "recovery stopped: %s" % exc
    report["tokens_used"] = budget.tokens_used - tokens_before
    report["calls_used"] = budget.calls_used - calls_before
    for outcome in report["outcomes"]:
        trace.log_ledger(
            "recovery_outcome",
            "recovered=%s stage=%s claim=%r query=%r sources=%s "
            "detail=%s"
            % (outcome["recovered"], outcome["stage"],
               outcome["claim"], outcome["query"],
               outcome["sources_added"], outcome["detail"]))
    trace.log_ledger(
        "recovery",
        "attempted=%d recovered=%d tokens=%d calls=%d"
        % (report["attempted"], report["recovered"],
           report["tokens_used"], report["calls_used"]))
    return verdict, report
