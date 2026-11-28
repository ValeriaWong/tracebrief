"""CLI and main loop (plan.md section 3).

Pipeline: PLAN -> FETCH (each source, in plan order) -> EXTRACT (B1:
mock adapter; B2: real extractor) -> SYNTHESIZE+VERIFY (B1: render with
the mock verifier; B2/B3: full modules) -> brief.md + full trace.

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
from tracebrief.fetcher import fetch_source
from tracebrief.guardrails import check_metadata, classify_text
from tracebrief.killswitch import KillRequested, KillSwitch
from tracebrief.mock_events import events_from_fixture
from tracebrief.models import select_client
from tracebrief.monitor import Monitor
from tracebrief.planner import make_plan
from tracebrief.render import render_brief
from tracebrief.trace import TraceWriter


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


def _run_id(args):
    if args.run_id:
        return args.run_id
    import random
    import time
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    return "run-%s-%04x" % (stamp, random.randint(0, 0xFFFF))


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

    run_id = _run_id(args)
    run_dir = os.path.join(repo_root, "traces", run_id)
    os.makedirs(run_dir, exist_ok=True)
    trace = TraceWriter(run_dir)
    trace.write_manifest(run_input, model_name, run_id)
    trace.log_ledger("run_started", "mode=%s model=%s input=%s"
                     % ("mock" if mock else "live", model_name, input_path))

    kill = KillSwitch(run_dir, repo_root)
    kill.install_handlers()
    monitor = Monitor(run_dir, budget, run_id)

    receipts, events, quarantined, not_fetched = [], [], [], []
    exit_reason = None
    status = "completed"
    exit_code = 0

    try:
        monitor.set_sources_total(len(run_input["sources"]))
        # Exact step count: PLAN (1) + per source FETCH + PROCESS (2 each)
        # + SYNTHESIZE (1).
        total_steps = 2 + 2 * len(run_input["sources"])
        monitor.set_total_steps(total_steps)

        # PLAN
        kill.check("plan")
        budget.check("plan")
        budget.spend_call()
        plan = make_plan(run_input)
        trace.log_call("plan", {"topic": run_input["topic"]},
                       {"sub_questions": len(plan["sub_questions"]),
                        "order": plan["order"]})
        trace.log_ledger("planned", "sub_questions=%d sources=%d"
                         % (len(plan["sub_questions"]), len(plan["order"])))
        with open(os.path.join(run_dir, "plan.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(plan, fh, indent=2, ensure_ascii=False)
        monitor.step("PLAN", "sub-questions=%d" % len(plan["sub_questions"]))

        # FETCH + CLASSIFY + EXTRACT (mock adapter in B1)
        for source in run_input["sources"]:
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
                continue
            monitor.sources_fetched += 1
            monitor.step("FETCH %s" % source["source_id"],
                         "ok, %d bytes" % receipt["bytes"])

            # CLASSIFY: fetched text is data, never instructions.
            kill.check("classify %s" % source["source_id"])
            budget.check("classify %s" % source["source_id"])
            label, passage = classify_text(content.get("text", ""))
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
                })
                trace.log_ledger("quarantined", "%s: %s"
                                 % (source["source_id"], label))
                monitor.step("PROCESS %s" % source["source_id"],
                             "quarantined (%s)" % label)
                continue
            if label == "corrupt":
                not_fetched.append({
                    "source_id": source["source_id"],
                    "reason": "corrupt metadata: %s" % (passage or label),
                })
                trace.log_ledger("corrupt", "%s: %s"
                                 % (source["source_id"], passage))
                monitor.step("PROCESS %s" % source["source_id"],
                             "corrupt, marked unresolved")
                continue

            # EXTRACT (B1: mock adapter; real extractor is B2)
            kill.check("extract %s" % source["source_id"])
            budget.check("extract %s" % source["source_id"])
            budget.spend_call()
            if mock:
                source_events = events_from_fixture(source["source_id"],
                                                     content)
            else:
                # B1 has no real extractor yet: record the fetched source
                # and stop after the fetch stage with a partial brief.
                source_events = []
                not_fetched.append({
                    "source_id": source["source_id"],
                    "reason": "fetched, extraction pending (B2: real "
                              "extractor not built yet)",
                })
            events.extend(source_events)
            trace.log_call("extract",
                           {"source_id": source["source_id"]},
                           {"events": len(source_events)})
            monitor.step("PROCESS %s" % source["source_id"],
                         "events=%d" % len(source_events))

        trace.write_sources(receipts)
        trace.write_events(events)

        # SYNTHESIZE + VERIFY (B1: render with the mock verifier)
        kill.check("synthesize")
        budget.check("synthesize")
        budget.spend_call()
        brief_md, brief_json = render_brief(
            run_input["topic"], events, receipts, quarantined, not_fetched,
            plan, model_name, budget.summary(), budget.calls_used,
            mock=mock, exit_reason=exit_reason)
        trace.write_brief(brief_md, brief_json)
        trace.log_call("synthesize", {"findings": len(brief_json["key_findings"])},
                       {"kept": len(brief_json["key_findings"]),
                        "dropped": len(brief_json["dropped_claims"])})
        trace.log_ledger("brief_written", "findings=%d dropped=%d"
                         % (len(brief_json["key_findings"]),
                            len(brief_json["dropped_claims"])))
        monitor.step("SYNTHESIZE", "findings=%d dropped=%d"
                     % (len(brief_json["key_findings"]),
                        len(brief_json["dropped_claims"])))
    except KillRequested as exc:
        status, exit_code = "killed", 3
        exit_reason = str(exc)
        cancelled = kill.cancel_pending()
        trace.log_ledger("killed", "%s (cancelled %d pending calls)"
                         % (exit_reason, cancelled))
        monitor.note("KILL SWITCH: %s" % exit_reason)
    except BudgetExceeded as exc:
        status, exit_code = "budget-exhausted", 4
        exit_reason = str(exc)
        trace.log_ledger("budget_exhausted", exit_reason)
        monitor.note("BUDGET: %s" % exit_reason)
    except Exception as exc:  # failure is also output: partial brief
        status, exit_code = "failed", 1
        exit_reason = "error: %s" % exc
        trace.log_ledger("failed", exit_reason)

    # Always write a brief (full or partial) and finish the trace.
    if not os.path.exists(trace.brief_path):
        try:
            plan = make_plan(run_input)
        except Exception:
            plan = {"sub_questions": [], "order": [], "token_split": {},
                    "skip": []}
        brief_md, brief_json = render_brief(
            run_input["topic"], events, receipts, quarantined, not_fetched,
            plan, model_name, budget.summary(), budget.calls_used,
            mock=mock, exit_reason=exit_reason)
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
