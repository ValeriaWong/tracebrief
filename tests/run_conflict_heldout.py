#!/usr/bin/env python3
"""M3 held-out paraphrase conflict evaluation (tests only).

Runs the production Likert judge (synthesizer.judge_conflict_pairs)
over tests/conflict-heldout.json through the connector helpers, in
batches of 8, and writes tests/conflict-heldout-results.md.
Detection = expected conflict scored Likert > 8. False alarm =
expected agree scored Likert > 8. The 6-8 possible band counts as
not confirmed, matching production.

Usage (from the repo root):
    python3 tests/run_conflict_heldout.py
"""

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from live_harness import check_helpers, make_clients  # noqa: E402
from tracebrief.budget import Budget  # noqa: E402
from tracebrief.synthesizer import (  # noqa: E402
    _candidate_pairs, classify_likert, detect_conflicts,
    judge_conflict_pairs)


class _Trace:
    def __init__(self):
        self.calls = []
        self.ledger = []

    def log_call(self, tool, args, result, tokens=0):
        self.calls.append({"tool": tool, "result": result,
                           "tokens": tokens})

    def log_ledger(self, action, result, tokens=0):
        self.ledger.append({"action": action, "result": result})


class _Kill:
    def check(self, what="step"):
        return None


def _finding(source_id, statement):
    return {"source_id": source_id,
            "citation": source_id + ":E1",
            "statement": statement,
            "excerpt": statement,
            "status": "kept", "reason": "", "kind": "main_result",
            "entities": []}


def main():
    groq_ok, gemini_ok = check_helpers()
    print("helpers: groq=%s gemini=%s" % (groq_ok, gemini_ok),
          flush=True)
    if not groq_ok and not gemini_ok:
        print("no model helper reachable; refusing to run",
              file=sys.stderr)
        return 2
    with open(os.path.join(REPO_ROOT, "tests",
                           "conflict-heldout.json"),
              encoding="utf-8") as fh:
        heldout = json.load(fh)["pairs"]
    primary, backup = make_clients()
    budget = Budget.from_input({})
    trace = _Trace()
    kill = _Kill()
    rows = []
    candidate_hits = 0
    for start in range(0, len(heldout), 8):
        batch = heldout[start:start + 8]
        pairs = []
        for item in batch:
            first = _finding(item["id"] + "-a", item["a"])
            second = _finding(item["id"] + "-b", item["b"])
            # Candidate-generation check: would production even offer
            # this pair to the judge?
            offered = _candidate_pairs([first, second])
            # A deterministic conflict is already decided in
            # production, so it counts as reached even though it is
            # excluded from model candidates.
            if offered or detect_conflicts([first, second]):
                candidate_hits += 1
            pairs.append((first, second,
                          offered[0][2] if offered else {}))
        outcome = judge_conflict_pairs(primary, backup, pairs, budget,
                                       kill, trace)
        score_by_id = {}
        for record in outcome["conflicts"] + outcome["possible"]:
            score_by_id[record["side_a"]["source_id"]] = record
        # Pairs judged below 6 produce no record; recover their score
        # from the summary only in aggregate. For the table, re-judge
        # is wasteful: mark them "<6" via a second pass marker.
        for item, (first, _second, _meta) in zip(batch, pairs):
            record = score_by_id.get(first["source_id"])
            rows.append({
                "id": item["id"],
                "expected": item["expected"],
                "likert": (record["likert_score"] if record
                           else "<6"),
                "band": (classify_likert(record["likert_score"])
                         if record else "none"),
                "point": record["point"] if record else "",
            })
        print("batch %d: judged=%d confirmed=%d possible=%d max=%s"
              % (start // 8 + 1, outcome["summary"]["judged_pairs"],
                 outcome["summary"]["confirmed"],
                 outcome["summary"]["possible"],
                 outcome["summary"]["max_likert"]), flush=True)
    conflicts_expected = [r for r in rows
                          if r["expected"] == "conflict"]
    agree_expected = [r for r in rows if r["expected"] == "agree"]
    detected = [r for r in conflicts_expected
                if r["band"] == "confirmed"]
    false_alarms = [r for r in agree_expected
                    if r["band"] == "confirmed"]
    possible_rows = [r for r in rows if r["band"] == "possible"]
    lines = [
        "# Conflict held-out results (M3, 2026-12-18)",
        "",
        "Production Likert judge (synthesizer.judge_conflict_pairs) "
        "over tests/conflict-heldout.json: %d self-written paraphrase "
        "pairs (%d expected conflict, %d expected agree), none from "
        "the Trap Pack. Confirmed = Likert > 8; possible = 6-8 (not "
        "counted as confirmed); below 6 = no conflict."
        % (len(rows), len(conflicts_expected), len(agree_expected)),
        "",
        "- Detection: %d/%d expected conflicts confirmed."
        % (len(detected), len(conflicts_expected)),
        "- False alarms: %d/%d expected-agree pairs confirmed."
        % (len(false_alarms), len(agree_expected)),
        "- Possible band (6-8): %d pair(s)." % len(possible_rows),
        "- Candidate generation offered %d/%d pairs to the judge "
        "(checked per pair in isolation)." % (candidate_hits,
                                              len(rows)),
        "- Judge calls: %d, tokens: %d (offline, not charged to a "
        "run budget)." % (len(trace.calls), budget.tokens_used),
        "",
        "| Pair | Expected | Likert | Band | Point |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append("| %s | %s | %s | %s | %s |"
                     % (row["id"], row["expected"], row["likert"],
                        row["band"], row["point"].replace("|", "/")))
    lines.append("")
    lines.append("Scores below 6 are recorded as <6: the production "
                 "judge returns records only for the possible and "
                 "confirmed bands, and the exact low score does not "
                 "change any brief.")
    lines.append("")
    out_path = os.path.join(REPO_ROOT, "tests",
                            "conflict-heldout-results.md")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("detection %d/%d, false alarms %d/%d, possible %d, "
          "candidate hits %d/%d, tokens %d"
          % (len(detected), len(conflicts_expected),
             len(false_alarms), len(agree_expected),
             len(possible_rows), candidate_hits, len(rows),
             budget.tokens_used))
    print("wrote %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
