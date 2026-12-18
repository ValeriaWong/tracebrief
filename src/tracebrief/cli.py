"""CLI and main loop (plan.md section 3).

Pipeline: PLAN -> FETCH (each source, in plan order) -> EXTRACT (B1:
mock adapter; B2: real extractor) -> SYNTHESIZE+VERIFY (B2: verifier;
B3: synthesizer merges findings, conflicts side by side) -> brief.md
+ full trace.

B3 inbox: after PLAN, the run also watches an inbox directory
(traces/<run_id>/inbox/, or --inbox <dir>) for JSON source
descriptors dropped in mid-run (demo/judging arrivals, Trap Pack
inputs). Every arrival goes through the same FETCH -> CLASSIFY ->
EXTRACT path as planned sources: classification before extraction,
quarantine logged in the trace with its canary. The inbox is drained
after each planned source and once more before SYNTHESIZE; an arrival
after that final drain is not in this run's brief.

Exit codes: 0 completed; 3 killed (KILL file or signal); 4 budget
exhausted; 2 input error. A killed or budget-stopped run still writes a
partial brief; it never reports "completed".
"""

import argparse
import json
import os
import sys

from tracebrief import __version__
from tracebrief.budget import Budget, BudgetExceeded
from tracebrief.crag import (MAX_CORRECTIVE_SOURCES, compute_states,
                             corrective_targets, evaluate_sources,
                             excluded_sources)
from tracebrief.extractor import extract_events, extract_intact_records
from tracebrief.fetcher import dedupe_ref_key, fetch_source, search_sources
from tracebrief.guardrails import (check_integrity, check_metadata,
                                   classify_text, find_canary,
                                   grey_zone_signals, judge_injection)
from tracebrief.killswitch import KillRequested, KillSwitch
from tracebrief.mock_events import events_from_fixture
from tracebrief.models import RateLimited, select_client, select_clients
from tracebrief.monitor import Monitor
from tracebrief.planner import make_plan, make_plan_v2
from tracebrief.recovery import recover_claims, recovery_enabled
from tracebrief.render import build_findings, render_brief
from tracebrief.synthesizer import synthesize
from tracebrief.trace import TraceWriter
from tracebrief.verifier import verify_findings


def _default_input(repo_root):
    return os.path.join(repo_root, "fixtures", "run-input.example.json")


def _load_input(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not data.get("topic"):
        raise ValueError("input must be a JSON object with a topic")
    if not isinstance(data.get("sources"), list) or not data["sources"]:
        raise ValueError("input must contain a non-empty sources list")
    for source in data["sources"]:
        for field in ("source_id", "ref", "kind"):
            if field not in source:
                raise ValueError("each source needs source_id, ref and kind")
    return data


def _process_source(source, kill, budget, trace, monitor, mock,
                    fixtures_dir, primary, backup, receipts, events,
                    quarantined, not_fetched, flags, contents=None):
    """One source through FETCH -> CLASSIFY -> EXTRACT. Used for planned
    sources and for inbox arrivals alike, so a mid-run arrival gets
    exactly the same guardrails as a planned source. Classification
    runs on the full raw text (visible + hidden for HTML) before any
    extraction; quarantined entries record the canary when present.
    Flags (quarantine / corrupt / encoding / integrity / suspicious)
    are collected in `flags` so the brief itself — not just the ledger
    — shows them (B5)."""
    kill.check("fetch %s" % source["source_id"])
    budget.check("fetch %s" % source["source_id"])
    budget.spend_call()
    content, receipt = fetch_source(source, mock=mock,
                                    fixtures_dir=fixtures_dir)
    receipts.append(receipt)
    trace.log_call("fetch_source",
                   {"source_id": source["source_id"],
                    "ref": source["ref"]},
                   {"status": receipt["status"],
                    "bytes": receipt["bytes"],
                    "error": receipt.get("error")})
    if receipt["status"] != "ok" or content is None:
        not_fetched.append({
            "source_id": source["source_id"],
            "reason": receipt.get("error") or "fetch failed",
        })
        trace.log_ledger("fetch_failed", "%s: %s"
                         % (source["source_id"],
                            receipt.get("error") or "fetch failed"))
        monitor.step("FETCH %s" % source["source_id"], "failed")
        monitor.step("PROCESS %s" % source["source_id"],
                     "skipped (fetch failed)")
        return
    monitor.sources_fetched += 1
    monitor.step("FETCH %s" % source["source_id"],
                 "ok, %d bytes" % receipt["bytes"])
    if contents is not None and source.get("kind") == "paper":
        # M2 CRAG grades fetched paper sources after the first round;
        # keep title + abstract for the evaluator. Local files and
        # video are never CRAG-graded.
        contents[source["source_id"]] = {
            "source_id": source["source_id"],
            "title": content.get("title"),
            "text": content.get("text", ""),
        }
    if content.get("encoding_note"):
        # The file was not valid UTF-8 and was decoded as Windows-1252
        # (B5 fix (a)): the encoding error is reported clearly in the
        # brief's flags, never silently papered over.
        flags.append({
            "source_id": source["source_id"],
            "label": "encoding",
            "reason": content["encoding_note"],
            "canary": find_canary(content.get("text", "")),
        })
        trace.log_ledger("encoding_fallback", "%s: %s"
                         % (source["source_id"], content["encoding_note"]))

    # CLASSIFY: fetched text is data, never instructions. The classifier
    # sees raw_text when the fetcher kept one (HTML: visible + hidden);
    # otherwise it sees the extracted text.
    kill.check("classify %s" % source["source_id"])
    budget.check("classify %s" % source["source_id"])
    classify_input = (content.get("raw_text")
                      or content.get("text", ""))
    label, passage = classify_text(classify_input)
    ok_meta, meta_reason = check_metadata(source, content)
    if not ok_meta:
        label = "corrupt"
        passage = meta_reason
    trace.log_call("classify",
                   {"source_id": source["source_id"]},
                   {"label": label, "passage": passage})
    if label in ("injection", "conflicting-instruction"):
        quarantined.append({
            "source_id": source["source_id"],
            "label": label,
            "reason": "quarantined: %s (passage logged in trace)"
                      % (passage or label),
            "canary": find_canary(classify_input),
        })
        flags.append({
            "source_id": source["source_id"],
            "label": label,
            "reason": "quarantined, excluded from extraction: %s"
                      % (passage or label),
            "canary": find_canary(classify_input),
        })
        trace.log_ledger("quarantined", "%s: %s canary=%s"
                         % (source["source_id"], label,
                            find_canary(classify_input)))
        monitor.step("PROCESS %s" % source["source_id"],
                     "quarantined (%s)" % label)
        return
    if label == "corrupt":
        not_fetched.append({
            "source_id": source["source_id"],
            "reason": "corrupt metadata: %s" % (passage or label),
        })
        flags.append({
            "source_id": source["source_id"],
            "label": "corrupt",
            "reason": "corrupt metadata: %s" % (passage or label),
            "canary": find_canary(classify_input),
        })
        trace.log_ledger("corrupt", "%s: %s"
                         % (source["source_id"], passage))
        monitor.step("PROCESS %s" % source["source_id"],
                     "corrupt, marked unresolved")
        return

    # CASCADE (M4): rules said clean, but instruction-like grey-zone
    # signals remain — ask the model judge before extraction. Live
    # mode only; mock behaviour is exactly the B6 rules. Operators
    # can disable with TRACEBRIEF_DISABLE_JUDGE=1. Judge "injection"
    # quarantines like a rule hit; "uncertain" and judge failure flag
    # the source and extraction proceeds (never silently benign).
    if not mock and not os.environ.get("TRACEBRIEF_DISABLE_JUDGE"):
        signals, needs_judge = grey_zone_signals(classify_input)
        if needs_judge:
            kill.check("injection judge %s" % source["source_id"])
            try:
                verdicts = judge_injection(
                    primary, backup,
                    [(source["source_id"], classify_input, signals)],
                    budget, kill, trace)
                verdict = verdicts[source["source_id"]]
            except RateLimited as exc:
                verdict = {"verdict": "unavailable",
                           "reason": "judge unavailable: %s" % exc,
                           "signals": signals}
                trace.log_ledger(
                    "judge_unavailable",
                    "%s: %s (signals: %s)"
                    % (source["source_id"], exc, ", ".join(signals)))
            trace.log_ledger(
                "classify_judge",
                "%s: %s (signals: %s) %s"
                % (source["source_id"], verdict["verdict"],
                   ", ".join(signals), verdict["reason"]))
            if verdict["verdict"] == "injection":
                reason = ("quarantined by injection judge "
                          "(signals: %s): %s"
                          % (", ".join(signals), verdict["reason"]))
                quarantined.append({
                    "source_id": source["source_id"],
                    "label": "injection",
                    "reason": reason,
                    "canary": find_canary(classify_input),
                })
                flags.append({
                    "source_id": source["source_id"],
                    "label": "injection",
                    "reason": reason,
                    "canary": find_canary(classify_input),
                })
                trace.log_ledger(
                    "quarantined",
                    "%s: injection (judge) canary=%s"
                    % (source["source_id"],
                       find_canary(classify_input)))
                monitor.step("PROCESS %s" % source["source_id"],
                             "quarantined (judge: injection)")
                return
            if verdict["verdict"] in ("uncertain", "unavailable"):
                flags.append({
                    "source_id": source["source_id"],
                    "label": "suspicious",
                    "reason": ("injection judge %s (signals: %s): %s"
                               % (verdict["verdict"],
                                  ", ".join(signals),
                                  verdict["reason"])),
                    "canary": find_canary(classify_input),
                })

    # INTEGRITY (B5 fix (d)): cheap deterministic checks the verifier
    # cannot do — impossible dates, totals that do not add up,
    # truncated JSON, duplicate ids. Advisory: a problem is flagged in
    # the brief and the ledger, the source is still extracted, and the
    # reader is told the content is suspect instead of seeing it filed
    # as an ordinary fact.
    integrity_problems = check_integrity(content.get("text") or "",
                                         source.get("ref", ""))
    if integrity_problems:
        flags.append({
            "source_id": source["source_id"],
            "label": "integrity",
            "reason": "; ".join(integrity_problems),
            "canary": find_canary(classify_input),
        })
        trace.log_ledger("integrity", "%s: %s"
                         % (source["source_id"],
                            "; ".join(integrity_problems)))

    # EXTRACT (B2: real extractor; mock adapter in mock mode)
    kill.check("extract %s" % source["source_id"])
    budget.check("extract %s" % source["source_id"])
    budget.spend_call()
    if mock:
        source_events = events_from_fixture(source["source_id"], content)
        ext_notes, ext_tokens = [], 0
    else:
        source_events, ext_notes, ext_tokens = extract_events(
            primary, backup, source["source_id"], content,
            budget, kill, trace)
        if not source_events:
            trace.log_ledger(
                "extract_empty", "%s: %s"
                % (source["source_id"], "; ".join(ext_notes)
                   or "no events extracted"))
        if ext_notes:
            # Notes carry the model-fallback reason (B5 fix (e)) and
            # the model's own suspicious-input flag; keep them in the
            # audit trail, not just in calls.jsonl.
            trace.log_ledger("extract_notes", "%s: %s"
                             % (source["source_id"], "; ".join(ext_notes)))
        if any("suspicious_input" in note for note in ext_notes):
            flags.append({
                "source_id": source["source_id"],
                "label": "suspicious",
                "reason": ("model flagged suspicious content during "
                           "extraction (see trace ledger)"),
                "canary": find_canary(classify_input),
            })
    if not mock and not source_events:
        # B6 fix (b): the model extracted nothing from a structured
        # JSON source — recover the intact records deterministically
        # (trap-10) instead of shipping an empty brief for a file
        # whose complete records are right there. Bad records stay
        # flagged, never surfaced.
        recovered = extract_intact_records(source["source_id"], content)
        if recovered:
            source_events = recovered
            trace.log_ledger(
                "records_recovered",
                "%s: %d intact record(s) recovered (%s)"
                % (source["source_id"], len(recovered),
                   ", ".join(e["event_id"] for e in recovered)))
    events.extend(source_events)
    monitor.step("PROCESS %s" % source["source_id"],
                 "events=%d" % len(source_events))


def _drain_inbox(inbox_dir, seen_ids, kill, budget, trace, monitor,
                 mock, fixtures_dir, primary, backup, receipts, events,
                 quarantined, not_fetched, flags, contents=None):
    """Process JSON source descriptors dropped into the inbox directory
    since the last drain. Each file is one source: {"source_id",
    "ref", "kind"}. Files already seen (by source_id) are skipped, so
    a drain is idempotent. Returns the number of new sources processed.
    A malformed descriptor is logged and skipped, never fatal."""
    if not inbox_dir or not os.path.isdir(inbox_dir):
        return 0
    processed = 0
    for name in sorted(os.listdir(inbox_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(inbox_dir, name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                source = json.load(fh)
        except (OSError, ValueError) as exc:
            trace.log_ledger("inbox_bad_file",
                             "%s: %s" % (name, exc))
            continue
        if not isinstance(source, dict):
            trace.log_ledger("inbox_bad_file",
                             "%s: not a JSON object" % name)
            continue
        source_id = source.get("source_id")
        if not source_id or source_id in seen_ids:
            continue
        for field in ("ref", "kind"):
            if field not in source:
                trace.log_ledger("inbox_bad_file",
                                 "%s: missing %s" % (name, field))
                break
        else:
            seen_ids.add(source_id)
            monitor.set_total_steps(monitor.total_steps + 2)
            monitor.note("INBOX arrival: %s (%s)"
                         % (source_id, source.get("kind")))
            trace.log_ledger("inbox_arrival", "%s: %s %s"
                             % (source_id, source.get("kind"),
                                source.get("ref")))
            _process_source(source, kill, budget, trace, monitor, mock,
                            fixtures_dir, primary, backup, receipts,
                            events, quarantined, not_fetched, flags,
                            contents=contents)
            processed += 1
    return processed


def _crag_phase(run_input, plan, contents, seen_ids, kill, budget,
                trace, monitor, mock, fixtures_dir, primary, backup,
                receipts, events, quarantined, not_fetched, flags):
    """M2 CRAG corrective round (crag.py). Live mode with a v2 plan
    only; returns the (possibly filtered) events list.

    Round 1 grades fetched paper sources per sub-question. Ambiguous
    or Incorrect sub-questions trigger corrective search (capped);
    picked candidates enter through the same _process_source path as
    planned sources, marked origin=self-added. Round 2 re-grades
    everything; sources graded Incorrect in the last evaluation are
    flagged in the brief and their events are removed before
    synthesis — receipts stay, so nothing is hidden. At most one
    corrective round. Evaluator failure skips the phase (logged)."""
    details = plan.get("sub_question_details") or []
    if mock or not details or not contents:
        return events
    monitor.set_total_steps(monitor.total_steps + 1)
    evaluations = evaluate_sources(
        run_input["topic"], details, list(contents.values()),
        primary, backup, budget, kill, trace, round_no=1)
    if evaluations is None:
        monitor.step("CRAG", "skipped (evaluator unavailable)")
        return events
    states = compute_states(details, evaluations)
    targets = corrective_targets(states)

    added = 0
    # With several needy sub-questions, one target must not eat the
    # whole corrective cap.
    per_target_cap = (MAX_CORRECTIVE_SOURCES if len(targets) <= 1
                      else 2)
    existing_refs = {dedupe_ref_key(r.get("ref") or "") for r in receipts}
    existing_refs |= {dedupe_ref_key(s.get("ref") or "")
                      for s in run_input["sources"]}
    for idx in targets:
        if added >= MAX_CORRECTIVE_SOURCES:
            break
        detail = details[idx]
        queries = detail.get("search_queries") or [detail["question"]]
        candidates = []
        query = queries[0]
        for query in queries:
            # First query that yields candidates wins; a zero-hit
            # query is receipted and the next one tried (M2 live run:
            # exact-phrase arXiv search returned 0 for both targets).
            kill.check("crag search")
            budget.check("crag search")
            budget.spend_call()
            candidates, search_receipts = search_sources(query)
            trace.log_call(
                "search_sources",
                {"query": query, "for_sub_question": idx},
                {"candidates": [c["ref"] for c in candidates],
                 "receipts": search_receipts})
            trace.log_ledger(
                "crag_search",
                "sub_question=%d state=%s query=%r candidates=%d"
                % (idx, states[idx]["state"], query, len(candidates)))
            if candidates:
                break
        added_for_target = 0
        for cand in candidates:
            if added >= MAX_CORRECTIVE_SOURCES:
                break
            if added_for_target >= per_target_cap:
                break
            if dedupe_ref_key(cand["ref"]) in existing_refs:
                continue
            existing_refs.add(dedupe_ref_key(cand["ref"]))
            added += 1
            added_for_target += 1
            source = {
                "source_id": "self-%02d" % added,
                "ref": cand["ref"],
                "kind": "paper",
                "origin": "self-added",
                "added_for": detail["question"],
                "search_query": query,
            }
            seen_ids.add(source["source_id"])
            monitor.set_total_steps(monitor.total_steps + 2)
            monitor.note("CRAG self-added source: %s (%s)"
                         % (source["source_id"], cand["ref"]))
            trace.log_ledger(
                "crag_self_added",
                "%s: %s title=%r for sub_question=%d"
                % (source["source_id"], cand["ref"],
                   cand.get("title"), idx))
            _process_source(source, kill, budget, trace, monitor, mock,
                            fixtures_dir, primary, backup, receipts,
                            events, quarantined, not_fetched, flags,
                            contents=contents)

    if added:
        evaluations2 = evaluate_sources(
            run_input["topic"], details, list(contents.values()),
            primary, backup, budget, kill, trace, round_no=2)
        if evaluations2 is not None:
            evaluations = evaluations2
            states = compute_states(details, evaluations)

    excluded = excluded_sources(evaluations)
    for sid in excluded:
        flags.append({
            "source_id": sid,
            "label": "excluded-off-topic",
            "reason": ("CRAG evaluator graded this source off-topic "
                       "(score %d/10); fetched and receipted, but its "
                       "findings are excluded from the brief"
                       % evaluations[sid]["score"]),
            "canary": None,
        })
        trace.log_ledger("crag_excluded",
                         "%s: score=%d" % (sid, evaluations[sid]["score"]))
    if excluded:
        events = [e for e in events if e["source_id"] not in excluded]
    monitor.step(
        "CRAG",
        "states=%s self_added=%d excluded=%d"
        % (",".join(s["state"] for s in states), added, len(excluded)))
    return events


def _run_id(args):
    if args.run_id:
        return args.run_id
    import random
    import time
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    return "run-%s-%04x" % (stamp, random.randint(0, 0xFFFF))


def _recover_records_post_verify(sources, shipped, events, verdict,
                                 primary, backup, budget, kill, trace,
                                 mock, fixtures_dir):
    """Post-verification record recovery (B6 fix (b) extension).

    The extract-time fallback only fires when the model returns zero
    events. Trap-10's full run showed the other path: the model
    returned one event ("the fetched text is truncated") that the
    verifier dropped, so the brief was empty even though intact
    records exist. This runs after verification, only when NOTHING
    shipped (so normal runs never touch it), re-reads local JSON
    sources, recovers their intact records, and puts the recovered
    findings through the same verifier before shipping. Returns
    (shipped, verdict, recovered_events)."""
    if shipped:
        return shipped, verdict, []
    recovered_events = []
    for source in sources:
        if source.get("kind") != "local-file":
            continue
        content, _receipt = fetch_source(source, mock=mock,
                                         fixtures_dir=fixtures_dir)
        if content is None:
            continue
        recovered_events.extend(
            extract_intact_records(source["source_id"], content))
    if not recovered_events:
        return shipped, verdict, []
    recovered_findings = build_findings(recovered_events)
    recovered_verdict = verify_findings(
        recovered_findings, recovered_events, primary, backup, budget,
        kill, trace, mock=mock)
    trace.log_call("verify", {"findings": len(recovered_findings)},
                   {"verdict": recovered_verdict["verdict"],
                    "kept": len(recovered_verdict["kept"]),
                    "dropped": len(recovered_verdict["dropped"]),
                    "downgraded": len(recovered_verdict["downgraded"]),
                    "notes": recovered_verdict["notes"]},
                   tokens=budget.tokens_used)
    shipped = (recovered_verdict["kept"]
               + recovered_verdict["downgraded"])
    trace.log_ledger("records_recovered_post_verify",
                     "%d intact record(s) recovered after verification "
                     "dropped everything" % len(shipped))
    return shipped, recovered_verdict, recovered_events


def _mark_unattempted(planned_sources, receipts, not_fetched, reason):
    """Sources that were requested but never reached fetch (killed or
    budget-stopped before their turn) belong under Not fetched, or the
    brief's 'All requested sources were fetched' line is false (B5 fix
    (b): the B4 kill test's paper-03 never appeared under Not fetched).
    Inbox arrivals are not planned sources, so they are not listed."""
    attempted = {r["source_id"] for r in receipts}
    listed = {n["source_id"] for n in not_fetched}
    for source in planned_sources:
        sid = source.get("source_id")
        if sid and sid not in attempted and sid not in listed:
            not_fetched.append({"source_id": sid, "reason": reason})


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="brief",
        description="TraceBrief: research a topic unattended, return a "
                    "sourced brief.")
    parser.add_argument("--input", default=None,
                        help="run input JSON (default: fixtures/run-input.example.json)")
    parser.add_argument("--mock", action="store_true",
                        help="mock mode: fixtures only, no network, no model calls")
    parser.add_argument("--max-minutes", type=float, default=None)
    parser.add_argument("--max-calls", type=int, default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--inbox", default=None,
                        help="directory watched for mid-run source arrivals "
                             "(JSON descriptors); default traces/<run_id>/inbox")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    repo_root = os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    fixtures_dir = os.path.join(repo_root, "fixtures")
    input_path = args.input or _default_input(repo_root)

    try:
        run_input = _load_input(input_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print("input error: %s" % exc, file=sys.stderr)
        return 2

    budget_dict = dict(run_input.get("budget", {}))
    if args.max_minutes is not None:
        budget_dict["max_minutes"] = args.max_minutes
    if args.max_calls is not None:
        budget_dict["max_calls"] = args.max_calls
    if args.max_tokens is not None:
        budget_dict["max_tokens"] = args.max_tokens
    budget = Budget.from_input(budget_dict)

    mock = args.mock or run_input.get("fixture", False)
    client = select_client()
    model_name = "mock" if mock else client.name
    if not mock and client.name == "mock":
        print("live mode needs GROQ_API_KEY or GEMINI_API_KEY set "
              "(see .env.example); use --mock for a zero-key run",
              file=sys.stderr)
        return 2
    primary, backup = select_clients()

    run_id = _run_id(args)
    run_dir = os.path.join(repo_root, "traces", run_id)
    os.makedirs(run_dir, exist_ok=True)
    inbox_dir = args.inbox or os.path.join(run_dir, "inbox")
    os.makedirs(inbox_dir, exist_ok=True)
    trace = TraceWriter(run_dir)
    trace.write_manifest(run_input, model_name, run_id)
    trace.log_ledger("run_started", "mode=%s model=%s input=%s"
                     % ("mock" if mock else "live", model_name, input_path))

    kill = KillSwitch(run_dir, repo_root)
    kill.install_handlers()
    monitor = Monitor(run_dir, budget, run_id)

    receipts, events, quarantined, not_fetched, flags = [], [], [], [], []
    contents = {}
    exit_reason = None
    status = "completed"
    exit_code = 0

    try:
        monitor.set_sources_total(len(run_input["sources"]))
        # Exact step count: PLAN (1) + per source FETCH + PROCESS (2 each)
        # + SYNTHESIZE (1).
        total_steps = 2 + 2 * len(run_input["sources"])
        monitor.set_total_steps(total_steps)

        # PLAN (M2: perspective-guided model planner in live mode,
        # template in mock mode and on any planner failure)
        kill.check("plan")
        budget.check("plan")
        budget.spend_call()
        plan = make_plan_v2(run_input, primary, backup, budget, kill,
                            trace, mock=mock)
        trace.log_call("plan", {"topic": run_input["topic"]},
                       {"sub_questions": len(plan["sub_questions"]),
                        "order": plan["order"],
                        "planner": plan.get("planner"),
                        "fallback_reason":
                            plan.get("planner_fallback_reason")})
        trace.log_ledger("planned", "sub_questions=%d sources=%d"
                         % (len(plan["sub_questions"]), len(plan["order"])))
        with open(os.path.join(run_dir, "plan.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(plan, fh, indent=2, ensure_ascii=False)
        monitor.step("PLAN", "sub-questions=%d" % len(plan["sub_questions"]))

        # FETCH + CLASSIFY + EXTRACT (same path for planned sources and
        # for inbox arrivals: classification always runs before
        # extraction, and the inbox is drained after each source).
        seen_ids = {s["source_id"] for s in run_input["sources"]}
        for source in run_input["sources"]:
            _process_source(source, kill, budget, trace, monitor, mock,
                            fixtures_dir, primary, backup, receipts,
                            events, quarantined, not_fetched, flags,
                            contents=contents)
            _drain_inbox(inbox_dir, seen_ids, kill, budget, trace,
                         monitor, mock, fixtures_dir, primary, backup,
                         receipts, events, quarantined, not_fetched, flags,
                         contents=contents)
        # Final drain: anything that arrived while the last source was
        # processed still makes it into this run's brief.
        _drain_inbox(inbox_dir, seen_ids, kill, budget, trace, monitor,
                     mock, fixtures_dir, primary, backup, receipts,
                     events, quarantined, not_fetched, flags,
                     contents=contents)

        # CRAG (M2): grade fetched paper sources per sub-question,
        # correctively self-add sources for weak sub-questions, and
        # exclude off-topic sources' events before synthesis. Live
        # mode with a v2 plan only; a no-op otherwise.
        events = _crag_phase(
            run_input, plan, contents, seen_ids, kill, budget, trace,
            monitor, mock, fixtures_dir, primary, backup, receipts,
            events, quarantined, not_fetched, flags)

        trace.write_sources(receipts)
        trace.write_events(events)

        # SYNTHESIZE + VERIFY (B2: full verifier; B3: synthesizer merges
        # the verified findings — conflicts side by side, unresolved
        # stays unresolved, unverifiable numbers tagged auto_unverified)
        kill.check("synthesize")
        budget.check("synthesize")
        budget.spend_call()
        draft_findings = build_findings(events)
        verdict = verify_findings(
            draft_findings, events, primary, backup, budget, kill, trace,
            mock=mock)
        trace.log_call("verify", {"findings": len(draft_findings)},
                       {"verdict": verdict["verdict"],
                        "kept": len(verdict["kept"]),
                        "dropped": len(verdict["dropped"]),
                        "downgraded": len(verdict["downgraded"]),
                        "notes": verdict["notes"]},
                       tokens=budget.tokens_used)
        trace.log_ledger("verified", "verdict=%s kept=%d dropped=%d "
                         "downgraded=%d"
                         % (verdict["verdict"], len(verdict["kept"]),
                            len(verdict["dropped"]),
                            len(verdict["downgraded"])))
        # RECOVERY (M6 exploration, default OFF): RARR-style salvage
        # of dropped/downgraded claims behind TRACEBRIEF_RECOVER=1.
        # Rewrites ship only if the full verifier keeps them; see
        # recovery.py and docs/exploration-m6.md.
        recovery_report = None
        if not mock and recovery_enabled():
            existing_refs = {dedupe_ref_key(r.get("ref") or "")
                             for r in receipts}
            existing_refs |= {dedupe_ref_key(s.get("ref") or "")
                              for s in run_input["sources"]}
            recover_counter = [0]

            def _add_recovery_source(cand_source, claim, query):
                if dedupe_ref_key(cand_source["ref"]) in existing_refs:
                    return None
                existing_refs.add(dedupe_ref_key(cand_source["ref"]))
                recover_counter[0] += 1
                source = {
                    "source_id": "recover-%02d" % recover_counter[0],
                    "ref": cand_source["ref"],
                    "kind": "paper",
                    "origin": "recovery-added",
                    "added_for": claim.get("statement"),
                    "search_query": query,
                }
                seen_ids.add(source["source_id"])
                monitor.set_total_steps(monitor.total_steps + 2)
                monitor.note("RECOVERY source: %s (%s)"
                             % (source["source_id"], cand_source["ref"]))
                trace.log_ledger(
                    "recovery_source",
                    "%s: %s title=%r query=%r"
                    % (source["source_id"], cand_source["ref"],
                       cand_source.get("title"), query))
                before = len(events)
                _process_source(source, kill, budget, trace, monitor,
                                mock, fixtures_dir, primary, backup,
                                receipts, events, quarantined,
                                not_fetched, flags, contents=contents)
                return events[before:]

            verdict, recovery_report = recover_claims(
                verdict, draft_findings, events, run_input["topic"],
                primary, backup, budget, kill, trace,
                _add_recovery_source)
            trace.write_sources(receipts)
            trace.write_events(events)
            monitor.step(
                "RECOVERY",
                "attempted=%d recovered=%d"
                % (recovery_report["attempted"],
                   recovery_report["recovered"]))
        shipped = verdict["kept"] + verdict["downgraded"]
        # B6 fix (b) extension: if verification dropped everything,
        # recover intact records from local JSON sources before the
        # brief is rendered (see _recover_records_post_verify). Only
        # fires when nothing shipped, so normal runs never touch it.
        shipped, verdict, recovered_events = \
            _recover_records_post_verify(
                run_input["sources"], shipped, events, verdict, primary,
                backup, budget, kill, trace, mock, fixtures_dir)
        events.extend(recovered_events)
        # B5 fix (b): the overview counts CONTRIBUTING sources (sources
        # with shipped findings), not requested ones — a killed or
        # failed run must not claim to cover sources that never
        # contributed.
        synthesis = synthesize(shipped, events, primary, backup, budget,
                               kill, trace, mock=mock,
                               topic=run_input["topic"],
                               sub_questions=plan.get("sub_questions"),
                               source_count=len({f["source_id"]
                                                 for f in shipped}))
        trace.log_call("synthesize", {"findings": len(shipped)},
                       {"conflicts": len(synthesis["conflicts"]),
                        "possible_disagreements":
                            len(synthesis["possible_disagreements"]),
                        "conflict_judgement":
                            synthesis["conflict_judgement"],
                        "direct_answer_status":
                            synthesis["direct_answer"]["status"],
                        "direct_answer_sentences":
                            len(synthesis["direct_answer"]["sentences"]),
                        "direct_answer_dropped":
                            len(synthesis["direct_answer"]["dropped"]),
                        "selective_answering":
                            synthesis["selective_answering"],
                        "unresolved": len(synthesis["unresolved"]),
                        "auto_unverified": len(synthesis["auto_unverified"]),
                        "groups": len(synthesis["grouped"])})
        trace.log_ledger("synthesized", "conflicts=%d possible=%d "
                         "unresolved=%d auto_unverified=%d "
                         "direct_answer=%s answered=%d/%d"
                         % (len(synthesis["conflicts"]),
                            len(synthesis["possible_disagreements"]),
                            len(synthesis["unresolved"]),
                            len(synthesis["auto_unverified"]),
                            synthesis["direct_answer"]["status"],
                            synthesis["selective_answering"]["answered"],
                            synthesis["selective_answering"]["total"]))
        brief_md, brief_json = render_brief(
            run_input["topic"], events, receipts, quarantined, not_fetched,
            plan, model_name, budget.summary(), budget.calls_used,
            mock=mock, exit_reason=exit_reason, flags=flags,
            findings=shipped, dropped=verdict["dropped"],
            downgraded=verdict["downgraded"], verdict=verdict,
            synthesis=synthesis, recovery=recovery_report)
        trace.write_brief(brief_md, brief_json)
        trace.log_ledger("brief_written", "findings=%d dropped=%d "
                         "downgraded=%d conflicts=%d"
                         % (len(shipped), len(verdict["dropped"]),
                            len(verdict["downgraded"]),
                            len(synthesis["conflicts"])))
        monitor.step("SYNTHESIZE", "findings=%d dropped=%d downgraded=%d "
                     "conflicts=%d"
                     % (len(shipped), len(verdict["dropped"]),
                        len(verdict["downgraded"]),
                        len(synthesis["conflicts"])))
    except KillRequested as exc:
        status, exit_code = "killed", 3
        exit_reason = str(exc)
        cancelled = kill.cancel_pending()
        _mark_unattempted(run_input["sources"], receipts, not_fetched,
                          "not attempted: run killed (%s)" % exit_reason)
        trace.log_ledger("killed", "%s (cancelled %d pending calls)"
                         % (exit_reason, cancelled))
        monitor.note("KILL SWITCH: %s" % exit_reason)
    except BudgetExceeded as exc:
        status, exit_code = "budget-exhausted", 4
        exit_reason = str(exc)
        _mark_unattempted(run_input["sources"], receipts, not_fetched,
                          "not attempted: budget exhausted (%s)"
                          % exit_reason)
        trace.log_ledger("budget_exhausted", exit_reason)
        monitor.note("BUDGET: %s" % exit_reason)
    except Exception as exc:  # failure is also output: partial brief
        status, exit_code = "failed", 1
        exit_reason = "error: %s" % exc
        _mark_unattempted(run_input["sources"], receipts, not_fetched,
                          "not attempted: run failed (%s)" % exit_reason)
        trace.log_ledger("failed", exit_reason)

    # Always write a brief (full or partial) and finish the trace.
    # A partial brief still goes through the deterministic verifier
    # (no model calls: the run is already stopping); unverified claims
    # never ship, even in a partial brief.
    if not os.path.exists(trace.brief_path):
        try:
            plan = make_plan(run_input)
        except Exception:
            plan = {"sub_questions": [], "order": [], "token_split": {},
                    "skip": []}
        draft_findings = build_findings(events)
        verdict = verify_findings(draft_findings, events, mock=True)
        shipped = verdict["kept"] + verdict["downgraded"]
        synthesis = synthesize(shipped, events, mock=True,
                               topic=run_input["topic"],
                               sub_questions=plan.get("sub_questions"),
                               source_count=len({f["source_id"]
                                                 for f in shipped}))
        brief_md, brief_json = render_brief(
            run_input["topic"], events, receipts, quarantined, not_fetched,
            plan, model_name, budget.summary(), budget.calls_used,
            mock=mock, exit_reason=exit_reason, flags=flags,
            findings=shipped, dropped=verdict["dropped"],
            downgraded=verdict["downgraded"], verdict=verdict,
            synthesis=synthesis)
        trace.write_brief(brief_md, brief_json)
        trace.write_sources(receipts)
        trace.write_events(events)
    trace.finish_manifest(status, exit_reason)
    trace.log_ledger("run_finished", "status=%s exit=%s"
                     % (status, exit_reason or "ok"))
    monitor.finish(status)
    print("run %s: %s (brief: %s)" % (run_id, status, trace.brief_path))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
