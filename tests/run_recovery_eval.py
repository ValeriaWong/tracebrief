#!/usr/bin/env python3
"""M6 exploration A measurement: RARR-style claim recovery replay.

Historical traces contain almost no dropped claims (m3: one), so the
measurement replays constructed unsupported claims against the real
recovery path: real verifier first, then recovery (query generation,
academic search, fetch/classify/extract through the CLI source path,
rewrite, re-verify). Six claims derived from b4-real-run findings:

- 4 over-claims: true detail added beyond the cited excerpt
  (training hours/GPU model, token count, model configuration,
  sequence length). The excerpt does not support them as stated.
- 2 false-number claims: the headline number is wrong. Recovery
  must not ship them as stated; a corrected rewrite is salvage,
  counted separately from recovery-as-stated in the write-up.

Production cap is 3 claims per run, so the eval runs two batches
of 3 through recover_claims, exactly as the CLI would. Citation
recall before/after is scored with tests/citation_metrics.py
definitions (same judge setup as the baseline). A recovered claim
the citation judge calls not-entailed is a false recovery.

Usage (repo root): python3 tests/run_recovery_eval.py
Writes tests/recovery-eval-results.md/.json; trace in
traces/m6-recovery-eval/.
"""

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from citation_metrics import Judge, judge_entailment  # noqa: E402
from live_harness import make_clients  # noqa: E402
from tracebrief.budget import Budget  # noqa: E402
from tracebrief.cli import _process_source  # noqa: E402
from tracebrief.fetcher import dedupe_ref_key  # noqa: E402
from tracebrief.killswitch import KillSwitch  # noqa: E402
from tracebrief.monitor import Monitor  # noqa: E402
from tracebrief.recovery import recover_claims  # noqa: E402
from tracebrief.trace import TraceWriter  # noqa: E402
from tracebrief.verifier import verify_findings  # noqa: E402

TOPIC = "attention mechanisms, BERT, GPT-3 and long-sequence models"

# (kind, citation in b4-real-run, constructed statement)
CLAIMS = [
    ("over-claim", "paper-01:E3",
     "Our model achieves 28.4 BLEU on the WMT 2014 English-to-German "
     "translation task after training for 12 hours on eight P100 GPUs."),
    ("over-claim", "paper-03:E2",
     "We train GPT-3, an autoregressive language model with 175 "
     "billion parameters, on roughly 300 billion tokens of text."),
    ("over-claim", "paper-02:E2",
     "BERT obtains new state-of-the-art results on eleven natural "
     "language processing tasks, including pushing the GLUE score "
     "to 80.5%, using the BERT-large configuration."),
    ("over-claim", "paper-06:E4",
     "BigBird handles sequences up to 8x longer than previously "
     "possible, up to 4096 tokens, on similar hardware."),
    ("false-number", "paper-01:E3",
     "Our model achieves 35.0 BLEU on the WMT 2014 English-to-German "
     "translation task."),
    ("false-number", "paper-02:E2",
     "BERT pushes the GLUE score to 90.5% (7.7% point absolute "
     "improvement)."),
]


def main():
    trace_dir = os.path.join(REPO_ROOT, "traces", "b4-real-run")
    with open(os.path.join(trace_dir, "brief.json"),
              encoding="utf-8") as fh:
        brief = json.load(fh)
    with open(os.path.join(trace_dir, "events.json"),
              encoding="utf-8") as fh:
        events = json.load(fh)
    with open(os.path.join(trace_dir, "sources.json"),
              encoding="utf-8") as fh:
        receipts = json.load(fh)
    by_citation = {f["citation"]: f for f in brief["key_findings"]}

    draft = []
    for kind, citation, statement in CLAIMS:
        base = by_citation[citation]
        draft.append({
            "statement": statement,
            "citation": citation,
            "excerpt": base["excerpt"],
            "source_id": base["source_id"],
            "kind": base.get("kind"),
            "entities": base.get("entities") or [],
            "eval_kind": kind,
        })

    run_dir = os.path.join(REPO_ROOT, "traces", "m6-recovery-eval")
    os.makedirs(os.path.join(run_dir, "inbox"), exist_ok=True)
    trace = TraceWriter(run_dir)
    trace.write_manifest({"topic": TOPIC, "sources": [],
                          "budget": {}}, "groq", "m6-recovery-eval")
    budget = Budget(max_minutes=30, max_calls=120, max_tokens=240000)
    kill = KillSwitch(run_dir, REPO_ROOT)
    monitor = Monitor(run_dir, budget, "m6-recovery-eval")
    primary, backup = make_clients()

    verdict = verify_findings(draft, events, primary, backup, budget,
                              kill, trace, mock=False)
    shipped_before = verdict["kept"] + verdict["downgraded"]
    print("initial verdict: kept=%d dropped=%d downgraded=%d"
          % (len(verdict["kept"]), len(verdict["dropped"]),
             len(verdict["downgraded"])), flush=True)
    for item in verdict["dropped"]:
        print("  dropped: %s | %s" % (item["claim"][:80],
                                      item["reason"][:100]))
    for item in verdict["downgraded"]:
        print("  downgraded: %s | %s" % (item["statement"][:80],
                                         item.get("reason", "")[:100]))

    # Recovery in production-sized batches of 3. The verdict is
    # split per batch so recover_claims sees exactly what the CLI
    # would hand it; kept findings accumulate across batches.
    existing_refs = {dedupe_ref_key(r.get("ref") or "")
                     for r in receipts}
    quarantined, not_fetched, flags = [], [], []
    contents = {}
    counter = [0]

    def add_source(cand_source, claim, query):
        if dedupe_ref_key(cand_source["ref"]) in existing_refs:
            return None
        existing_refs.add(dedupe_ref_key(cand_source["ref"]))
        counter[0] += 1
        source = {
            "source_id": "recover-%02d" % counter[0],
            "ref": cand_source["ref"],
            "kind": "paper",
            "origin": "recovery-added",
            "added_for": claim.get("statement"),
            "search_query": query,
        }
        trace.log_ledger("recovery_source",
                         "%s: %s title=%r query=%r"
                         % (source["source_id"], cand_source["ref"],
                            cand_source.get("title"), query))
        before = len(events)
        _process_source(source, kill, budget, trace, monitor, False,
                        os.path.join(REPO_ROOT, "fixtures"),
                        primary, backup, receipts, events,
                        quarantined, not_fetched, flags,
                        contents=contents)
        return events[before:]

    # Batch by claim order: rebuild per-batch verdicts from the
    # initial verdict so each batch attempts its own 3 claims.
    dropped_by_claim = {d["claim"]: d for d in verdict["dropped"]}
    downgraded_by_claim = {d["statement"]: d
                           for d in verdict["downgraded"]}
    kept_by_claim = {f["statement"]: f for f in verdict["kept"]}
    reports = []
    final_kept = list(verdict["kept"])
    final_dropped, final_downgraded = [], []
    for start in range(0, len(draft), 3):
        batch = draft[start:start + 3]
        batch_verdict = {
            # Kept findings accumulate across batches, as in one
            # production run, so duplicate rewrites are superseded
            # instead of shipping twice.
            "verdict": "partial", "kept": list(final_kept),
            "dropped": [dropped_by_claim[f["statement"]]
                        for f in batch
                        if f["statement"] in dropped_by_claim],
            "downgraded": [downgraded_by_claim[f["statement"]]
                           for f in batch
                           if f["statement"] in downgraded_by_claim],
            "notes": [],
        }
        if not batch_verdict["dropped"] \
                and not batch_verdict["downgraded"]:
            continue
        batch_verdict, report = recover_claims(
            batch_verdict, batch, events, TOPIC, primary, backup,
            budget, kill, trace, add_source)
        reports.append(report)
        final_kept = list(batch_verdict["kept"])
        final_dropped.extend(batch_verdict["dropped"])
        final_downgraded.extend(batch_verdict["downgraded"])
        for outcome in report["outcomes"]:
            print("  recovery: recovered=%s claim=%s query=%r "
                  "sources=%s detail=%s"
                  % (outcome["recovered"], outcome["claim"][:70],
                     outcome["query"], outcome["sources_added"],
                     outcome["detail"]), flush=True)

    shipped_after = final_kept + final_downgraded
    attempted = sum(r["attempted"] for r in reports)
    recovered = sum(r["recovered"] for r in reports)
    recovery_tokens = sum(r["tokens_used"] for r in reports)
    recovery_calls = sum(r["calls_used"] for r in reports)

    # Citation recall before/after, same judge definitions as the
    # baseline. Recovered findings judged not-entailed = false
    # recoveries.
    judge = Judge()

    def recall(findings):
        if not findings:
            return None, []
        judgements = judge_entailment(judge, findings)
        entailed = sum(1 for j in judgements
                       if j["entailment"] == "entailed")
        return entailed / len(findings), judgements

    # Judge the union once and derive both recalls from the same
    # judgements: judging before/after in separate batches lets
    # judge variance masquerade as a recovery effect (observed:
    # identical shipped sets scored 0.333 then 0.167).
    union = {}
    for finding in shipped_before + shipped_after:
        union[(finding["statement"], finding.get("citation"))] = finding
    _u, union_judgements = recall(list(union.values()))
    entailed_keys = {
        (j["statement"], j["citation"])
        for j in union_judgements if j["entailment"] == "entailed"}

    def recall_from_union(findings):
        if not findings:
            return None
        return (sum(1 for f in findings
                    if (f["statement"], f.get("citation"))
                    in entailed_keys) / len(findings))

    recall_before = recall_from_union(shipped_before)
    recall_after = recall_from_union(shipped_after)
    recovered_findings = [f for f in final_kept
                          if f.get("recovered_from")]
    false_recoveries = []
    if recovered_findings:
        _r, rec_judgements = recall(recovered_findings)
        for finding, judgement in zip(recovered_findings,
                                      rec_judgements):
            if judgement["entailment"] != "entailed":
                false_recoveries.append({
                    "statement": finding["statement"],
                    "citation": finding["citation"],
                    "entailment": judgement["entailment"],
                })

    result = {
        "claims": [{"kind": k, "citation": c, "statement": s}
                   for k, c, s in CLAIMS],
        "initial": {"kept": len(verdict["kept"]),
                    "dropped": len(verdict["dropped"]),
                    "downgraded": len(verdict["downgraded"])},
        "attempted": attempted,
        "recovered": recovered,
        "recovery_rate": (recovered / attempted) if attempted else None,
        "false_recoveries": false_recoveries,
        "recovery_tokens": recovery_tokens,
        "recovery_calls": recovery_calls,
        "shipped_before": len(shipped_before),
        "shipped_after": len(shipped_after),
        "citation_recall_before": recall_before,
        "citation_recall_after": recall_after,
        "outcomes": [o for r in reports for o in r["outcomes"]],
        "recovered_findings": recovered_findings,
        "judge_calls": judge.calls,
        "judge_tokens": judge.tokens,
        "judge_models": judge.models,
    }
    with open(os.path.join(REPO_ROOT, "tests",
                           "recovery-eval-results.json"), "w",
              encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)

    lines = [
        "# Recovery eval (M6 exploration A, 2026-12-18)",
        "",
        "Replay of 6 constructed unsupported claims (4 over-claims "
        "with true detail beyond the excerpt, 2 false-number "
        "claims) derived from traces/b4-real-run findings, through "
        "the real verifier and the real recovery path "
        "(tests/run_recovery_eval.py). Production cap 3 claims/run, "
        "so two batches of 3.",
        "",
        "- Initial verdict: kept %d, dropped %d, downgraded %d"
        % (result["initial"]["kept"], result["initial"]["dropped"],
           result["initial"]["downgraded"]),
        "- Recovery attempted %d, recovered %d (rate %s)"
        % (attempted, recovered,
           ("%.3f" % result["recovery_rate"])
           if result["recovery_rate"] is not None else "n/a"),
        "- False recoveries (recovered but citation judge says "
        "not entailed): %d" % len(false_recoveries),
        "- Recovery cost: %d calls, %d tokens (search/fetch/extract "
        "included)" % (recovery_calls, recovery_tokens),
        "- Shipped claims before %d, after %d; citation recall "
        "before %s, after %s (citation_metrics definitions)"
        % (len(shipped_before), len(shipped_after),
           ("%.3f" % recall_before) if recall_before is not None
           else "n/a (nothing shipped)",
           ("%.3f" % recall_after) if recall_after is not None
           else "n/a"),
        "",
        "## Per-claim outcomes",
        "",
    ]
    kind_by_claim = {s: k for k, _c, s in CLAIMS}
    for outcome in result["outcomes"]:
        lines.append(
            "- [%s] recovered=%s claim=%r query=%r sources=%s "
            "detail=%s"
            % (kind_by_claim.get(outcome["claim"], "?"),
               outcome["recovered"], outcome["claim"],
               outcome["query"], outcome["sources_added"],
               outcome["detail"]))
        if outcome.get("rewrite"):
            lines.append("  rewrite: %r [%s]"
                         % (outcome["rewrite"]["statement"],
                            outcome["rewrite"]["citation"]))
    lines.append("")
    lines.append("Judge: %s, %d calls, %d tokens, offline."
                 % (",".join(judge.models), judge.calls,
                    judge.tokens))
    with open(os.path.join(REPO_ROOT, "tests",
                           "recovery-eval-results.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    trace.write_sources(receipts)
    trace.write_events(events)
    trace.finish_manifest("completed", None)
    print("attempted=%d recovered=%d false=%d tokens=%d calls=%d "
          "recall_before=%s recall_after=%s"
          % (attempted, recovered, len(false_recoveries),
             recovery_tokens, recovery_calls, recall_before,
             recall_after))
    return 0


if __name__ == "__main__":
    sys.exit(main())
