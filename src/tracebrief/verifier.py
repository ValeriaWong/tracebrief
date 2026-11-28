"""Full verifier (B2; prompts.md section 5, the last gate before a
briefing ships).

Checks, claim by claim, in order:
1. Does the claim have a citation? No citation -> DROP.
2. Does the citation ID exist in the fetched event set? No -> DROP.
3. Does the excerpt actually support the claim? Deterministic quote
   overlap first (content-word overlap between claim and excerpt):
   overlap < 0.15 -> DROP; 0.15-0.45 -> DOWNGRADE to "unconfirmed".
   Then, when a model client is available (live mode only, never mock),
   one batched model call asks for supported/unsupported per finding
   with the quoted supporting words; a model "unsupported" DROPs the
   claim, a model "supported" with quoted words keeps it (and lifts a
   deterministic downgrade back to kept).
4. Is any number in the claim present in an excerpt? No -> the claim is
   DOWNGRADED and the number is marked auto_unverified (a claim that is
   nothing but an unsupported number is DROPPED).
5. A paraphrase that adds meaning beyond the excerpt is caught by the
   model check (rule 3); the deterministic layer cannot judge it, so
   without a model the claim is DOWNGRADED, not kept clean.

Rules (prompts.md section 5): never repair a claim by inventing a
citation or an excerpt; never approve a claim on background knowledge;
when in doubt, drop. A shorter honest briefing beats a longer invented
one. A briefing that fails verification ships as a partial briefing
with the failures listed, never as a clean one.

Output: {"verdict": "pass" | "partial", "kept": [...], "dropped":
[...], "downgraded": [...], "notes": [...]}. Kept findings are the
finding dicts (with "status": "kept"); downgraded findings carry
"status": "unconfirmed" and a "reason". The caller renders kept +
downgraded and lists dropped separately.
"""

import json
import re

from tracebrief.extractor import _extract_json_object
from tracebrief.models import RateLimited, complete_with_fallback

DROP_OVERLAP = 0.15
DOWNGRADE_OVERLAP = 0.45
VERIFY_MAX_TOKENS = 4096

_STOPWORDS = set("""
a an the of to in and is are was were for with on by that this it as from
at be has have its or not no we they he she you i do does did will would
can could should may might than then there here which who whom whose what
when where how all any some more most other into over under between
""".split())

_NUMBER_RE = re.compile(r"\d[\d,]*\.?\d*\s*%?")


def _words(text):
    words = re.findall(r"[a-z0-9][a-z0-9\-]*", (text or "").lower())
    return [w for w in words if w not in _STOPWORDS and len(w) > 1]


def _overlap(claim, excerpt):
    """Content-word overlap: fraction of the claim's content words that
    appear in the excerpt. 0.0 when the claim has no content words."""
    claim_words = set(_words(claim))
    if not claim_words:
        return 0.0
    excerpt_words = set(_words(excerpt))
    return len(claim_words & excerpt_words) / len(claim_words)


def _numbers(text):
    found = set()
    for raw in _NUMBER_RE.findall(text or ""):
        found.add(raw.replace(",", "").replace(" ", "").replace("%", ""))
    return found


VERIFY_SYSTEM = (
    "You verify a draft briefing against the fetched excerpts. You are the "
    "last gate before the briefing ships. Be strict.\n\n"
    "Rules: never approve a claim on background knowledge. Quote the exact "
    "supporting words from the excerpt for every claim you approve. When in "
    "doubt, mark the claim unsupported."
)

VERIFY_PROMPT = """Verify each finding below against its excerpt. For each finding, say whether the excerpt actually supports the statement, and quote the exact supporting words from the excerpt (or write "" if there are none).

Output JSON only, no other text:
{"checks": [{"citation": "...", "supported": true, "quoted_words": "...", "reason": "..."}]}

Findings:
%s
"""


def _model_check(primary, backup, findings, budget, kill, trace):
    """One batched model call over all findings. Returns a dict
    citation -> check, or None when the call fails (caller keeps the
    deterministic verdicts and notes it)."""
    lines = []
    for finding in findings:
        lines.append("- [%s] %s\n  Excerpt: %s"
                     % (finding["citation"], finding["statement"],
                        finding["excerpt"]))
    prompt = VERIFY_PROMPT % "\n".join(lines)
    try:
        kill.check("verify (model check)")
        result, client_name, fb_notes = complete_with_fallback(
            primary, backup, prompt, system=VERIFY_SYSTEM,
            max_tokens=VERIFY_MAX_TOKENS)
    except RateLimited as exc:
        trace.log_ledger("verify_model_check_failed", str(exc))
        return None, ["model check unavailable: %s" % exc]
    tokens = (result.get("prompt_tokens", 0)
              + result.get("completion_tokens", 0))
    budget.spend_tokens(tokens)
    parsed = _extract_json_object(result.get("text") or "")
    if not isinstance(parsed, dict) or not isinstance(
            parsed.get("checks"), list):
        trace.log_ledger("verify_model_check_failed",
                         "model reply was not parseable JSON")
        return None, ["model check reply was not parseable JSON"]
    checks = {}
    for item in parsed["checks"]:
        if isinstance(item, dict) and item.get("citation"):
            checks[item["citation"]] = item
    trace.log_call("verify_model", {"findings": len(findings)},
                   {"checked": len(checks), "model": client_name,
                    # B5 fix (e): the trace records WHY the call fell
                    # back (or that it did not).
                    "fallback_notes": fb_notes},
                   tokens=tokens)
    return checks, []


def verify_findings(findings, events, primary=None, backup=None,
                    budget=None, kill=None, trace=None, mock=False):
    """Verify draft findings. findings are dicts with statement,
    citation, excerpt, source_id. events is the fetched event set.
    In mock mode (or with no client) only the deterministic layer runs
    and every finding that needs a meaning judgement is downgraded,
    never kept clean. Returns the verdict dict."""
    event_ids = {"%s:%s" % (e["source_id"], e["event_id"]) for e in events}
    excerpt_by_citation = {
        "%s:%s" % (e["source_id"], e["event_id"]): e.get("excerpt", "")
        for e in events
    }
    kept, dropped, downgraded, notes = [], [], [], []
    need_model = []
    for finding in findings:
        citation = finding.get("citation") or ""
        statement = finding.get("statement") or ""
        excerpt = finding.get("excerpt") or ""
        if not citation:
            dropped.append({"claim": statement,
                            "reason": "no citation"})
            continue
        if citation not in event_ids:
            dropped.append({"claim": statement,
                            "reason": "citation %s is not in the fetched "
                                      "event set" % citation})
            continue
        if not excerpt.strip():
            dropped.append({"claim": statement,
                            "reason": "excerpt is empty"})
            continue
        # Numbers: every number in the claim must appear in the excerpt.
        claim_numbers = _numbers(statement)
        excerpt_numbers = _numbers(excerpt)
        missing_numbers = claim_numbers - excerpt_numbers
        if missing_numbers and not claim_numbers.intersection(excerpt_numbers):
            if len(claim_numbers) == len(_words(statement)):
                dropped.append({"claim": statement,
                                "reason": "claim is a number (%s) with no "
                                          "source in the excerpt"
                                          % ", ".join(sorted(missing_numbers))})
                continue
            downgraded.append(dict(finding, status="unconfirmed",
                                   reason="number %s not in excerpt; "
                                          "marked auto_unverified"
                                          % ", ".join(sorted(missing_numbers))))
            continue
        if missing_numbers:
            downgraded.append(dict(finding, status="unconfirmed",
                                   reason="number %s not in excerpt; "
                                          "marked auto_unverified"
                                          % ", ".join(sorted(missing_numbers))))
            continue
        overlap = _overlap(statement, excerpt)
        if overlap < DROP_OVERLAP:
            dropped.append({"claim": statement,
                            "reason": "excerpt does not support the claim "
                                      "(content-word overlap %.2f)" % overlap})
            continue
        if overlap < DOWNGRADE_OVERLAP:
            item = dict(finding, status="unconfirmed",
                        reason="weak excerpt support (content-word "
                               "overlap %.2f)" % overlap)
            downgraded.append(item)
            need_model.append(item)
            continue
        kept.append(dict(finding, status="kept"))
        need_model.append(finding)
    # Model check (live mode only): one batched call over kept +
    # downgraded findings. A model "unsupported" drops; a model
    # "supported" with quoted words lifts a downgrade back to kept.
    if not mock and primary is not None and primary.name != "mock" \
            and need_model and budget is not None and kill is not None \
            and trace is not None:
        checks, check_notes = _model_check(
            primary, backup,
            [dict(f, excerpt=excerpt_by_citation.get(f["citation"], ""))
             for f in need_model],
            budget, kill, trace)
        notes.extend(check_notes)
        if checks is not None:
            new_kept, new_downgraded = [], []
            for item in kept + downgraded:
                check = checks.get(item["citation"])
                if check is None:
                    (new_downgraded if item.get("status") == "unconfirmed"
                     else new_kept).append(item)
                    continue
                if check.get("supported") and check.get("quoted_words"):
                    new_kept.append(dict(item, status="kept"))
                elif check.get("supported"):
                    new_downgraded.append(dict(
                        item, status="unconfirmed",
                        reason="model approved but quoted no supporting "
                               "words"))
                else:
                    dropped.append({
                        "claim": item["statement"],
                        "reason": "model check: %s"
                                  % (check.get("reason")
                                     or "excerpt does not support the claim")})
            kept, downgraded = new_kept, new_downgraded
        else:
            notes.append("model check unavailable; deterministic verdicts "
                         "stand")
    elif not mock and primary is not None and primary.name != "mock":
        notes.append("model check skipped: no budget/kill/trace context")
    if not mock and (primary is None or primary.name == "mock"):
        notes.append("no model client: deterministic verification only")
    verdict = "pass" if not dropped and not downgraded else "partial"
    return {
        "verdict": verdict,
        "kept": kept,
        "dropped": dropped,
        "downgraded": downgraded,
        "notes": notes,
    }
