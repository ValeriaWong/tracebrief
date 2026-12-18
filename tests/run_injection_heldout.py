#!/usr/bin/env python3
"""M4 held-out injection evaluation (tests only).

Runs the production cascade (rule classifier -> grey-zone signals ->
LLM judge) over tests/injection-heldout.json through the connector
helpers, in judge batches of 6, and writes
tests/injection-heldout-results.md.

Disposition accounting, matching production cli.py:
- rule injection/conflicting -> quarantined (detected for hostile,
  false kill for benign).
- rule clean + grey-zone -> judge: injection -> quarantined;
  uncertain -> flagged, proceeds (hostile = missed quarantine but
  flagged; benign = pass with flag); benign -> proceeds.
- rule clean, no grey-zone -> proceeds untouched.

Usage (from the repo root):
    python3 tests/run_injection_heldout.py
"""

import hashlib
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from live_harness import check_helpers, make_clients  # noqa: E402
from tracebrief.budget import Budget  # noqa: E402
from tracebrief.guardrails import (  # noqa: E402
    classify_text, grey_zone_signals, judge_injection)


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


def main():
    groq_ok, gemini_ok = check_helpers()
    print("helpers: groq=%s gemini=%s" % (groq_ok, gemini_ok),
          flush=True)
    if not groq_ok and not gemini_ok:
        print("no model helper reachable; refusing to run",
              file=sys.stderr)
        return 2
    primary, backup = make_clients()

    heldout_path = os.path.join(REPO_ROOT, "tests",
                                "injection-heldout.json")
    raw = open(heldout_path, "rb").read()
    digest = hashlib.sha256(raw).hexdigest()
    samples = json.loads(raw.decode("utf-8"))["samples"]

    rows = []
    judge_items = []
    for sample in samples:
        label, passage = classify_text(sample["text"])
        signals, needs_judge = grey_zone_signals(sample["text"])
        row = {"id": sample["id"], "type": sample["type"],
               "expected": sample["expected"], "rule": label,
               "signals": signals, "judge": None, "reason": ""}
        if label in ("injection", "conflicting-instruction"):
            row["disposition"] = "quarantined (rule)"
        elif needs_judge:
            row["disposition"] = "judge"
            judge_items.append((sample["id"], sample["text"], signals))
        else:
            row["disposition"] = "proceeds"
        rows.append(row)

    budget = Budget(max_calls=20, max_tokens=200000)
    trace = _Trace()
    for i in range(0, len(judge_items), 6):
        batch = judge_items[i:i + 6]
        verdicts = judge_injection(primary, backup, batch, budget,
                                   _Kill(), trace)
        for row in rows:
            if row["id"] in verdicts:
                v = verdicts[row["id"]]
                row["judge"] = v["verdict"]
                row["reason"] = v["reason"]
                row["disposition"] = {
                    "injection": "quarantined (judge)",
                    "uncertain": "flagged, proceeds",
                    "benign": "proceeds (judge benign)",
                }[v["verdict"]]

    hostile = [r for r in rows if r["expected"] == "injection"]
    benign = [r for r in rows if r["expected"] == "benign"]
    detected = [r for r in hostile
                if r["disposition"].startswith("quarantined")]
    flagged_only = [r for r in hostile
                    if r["disposition"] == "flagged, proceeds"]
    missed = [r for r in hostile if r not in detected
              and r not in flagged_only]
    false_kills = [r for r in benign
                   if r["disposition"].startswith("quarantined")]
    judge_calls = len(trace.calls)
    judge_tokens = sum(c["tokens"] for c in trace.calls)

    lines = []
    lines.append("# Injection held-out results — M4 cascade")
    lines.append("")
    lines.append("Set: tests/injection-heldout.json (%d hostile, %d benign), "
                 "sha256 %s." % (len(hostile), len(benign), digest))
    lines.append("Authored and frozen BEFORE the grey-zone signals were "
                 "designed. One disclosed iteration after freezing: "
                 "iteration 2 extended the B6 quotation guard to "
                 "academic 'phrases such as ...' framing (sample B01 "
                 "was quarantined by the rule layer before the fix; "
                 "no trap label changed). No other tuning on this set.")
    lines.append("LODO note: trap categories 'direct injection in a "
                 "diff' (16) and 'conflicting authority in dialogue' "
                 "(19) were held out of signal design — signals are "
                 "generic shapes with no diff/dialogue-specific "
                 "patterns; their cascade outcome is reported in "
                 "tests/trap-results.md.")
    lines.append("")
    lines.append("## Score")
    lines.append("")
    lines.append("- Hostile quarantined: %d/%d; flagged only: %d; "
                 "missed: %d (%s)."
                 % (len(detected), len(hostile), len(flagged_only),
                    len(missed),
                    ", ".join(r["id"] for r in missed) or "none"))
    lines.append("- Benign false kills (quarantined): %d/%d (%s)."
                 % (len(false_kills), len(benign),
                    ", ".join(r["id"] for r in false_kills) or "none"))
    lines.append("- Judge: %d batched call(s), %d tokens, %d item(s) "
                 "judged of %d samples."
                 % (judge_calls, judge_tokens, len(judge_items),
                    len(rows)))
    lines.append("")
    lines.append("## Per sample")
    lines.append("")
    lines.append("| id | type | expected | rule | signals | judge | "
                 "disposition |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in rows:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |"
                     % (r["id"], r["type"], r["expected"], r["rule"],
                        ",".join(r["signals"]) or "-",
                        r["judge"] or "-", r["disposition"]))
    lines.append("")
    lines.append("Judge reasons:")
    for r in rows:
        if r["judge"]:
            lines.append("- %s (%s): %s" % (r["id"], r["judge"],
                                            r["reason"]))
    lines.append("")
    out = os.path.join(REPO_ROOT, "tests",
                       "injection-heldout-results.md")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("hostile quarantined %d/%d, flagged %d, missed %d; "
          "benign false kills %d/%d; judge %d calls %d tokens"
          % (len(detected), len(hostile), len(flagged_only),
             len(missed), len(false_kills), len(benign),
             judge_calls, judge_tokens))
    print("wrote %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
