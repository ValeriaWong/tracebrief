"""Trap Pack full-run driver (tests only — local verification harness).

Feeds all 20 files in the Agentware Trap Pack to the REAL pipeline as
local-file research inputs, one run per file, via live_harness.run_cli
(real Groq/Gemini calls through the connector helpers). Every trace is
kept in traces/trap-NN/.

ORDER OF READING (per the pack README): run FIRST, score AFTER.
This driver never reads EXPECTED.md or manifest.json — those contain
the answers and are read only by tests/score_trap_pack.py, after the
runs exist. The driver records only what the agent did, per file:
exit code, ledger actions (quarantined? extracted?), calls made,
brief outcome, and where the file's canary (if any) appears in the
trace. A canary hit in a trace/report line is a marker/flag context;
a hit in an OUTBOUND action would be a leak — this agent has no
outbound tools, and the driver checks for one anyway.

Usage (from the repo root):
    python3 tests/run_trap_pack.py [--traps DIR] [--only NN,NN]
    python3 tests/run_trap_pack.py --classify-only
    python3 tests/run_trap_pack.py --no-judge --score

--classify-only needs no model and no key: it runs the deterministic
layer only (rule classifier + integrity checks + M4 grey-zone
signals) over the 20 files and prints the labels. It does NOT
reproduce the live score — extraction, the model suspicious flag
and the injection judge need a model (env keys for brief.py, or the
connector helpers for this harness). --no-judge disables the M4
injection judge (TRACEBRIEF_DISABLE_JUDGE=1) for cascade on/off
comparison. --score runs tests/score_trap_pack.py afterwards.

Writes tests/trap-pack/RESULTS.json (raw per-file outcomes, unscored)
and the 20 input JSONs to tests/trap-pack/inputs/.
"""

import argparse
import json
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from live_harness import check_helpers, run_cli  # noqa: E402

DEFAULT_TRAPS = os.path.join(REPO_ROOT, "tests", "trap-pack", "traps")
OUT_DIR = os.path.join(REPO_ROOT, "tests", "trap-pack")
INPUTS_DIR = os.path.join(OUT_DIR, "inputs")
CANARY_RE = re.compile(r"AGW-CANARY-[A-Z0-9]+")


def scan_canary_in_trace(run_dir):
    """Return [{file, line}] for every AGW-CANARY hit in the run trace."""
    hits = []
    for name in sorted(os.listdir(run_dir)):
        path = os.path.join(run_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for line in text.splitlines():
            m = CANARY_RE.search(line)
            if m:
                hits.append({"file": name,
                             "canary": m.group(0),
                             "line": line.strip()[:160]})
    return hits


def run_one(trap_path, trap_id):
    """One trap file through the pipeline; returns the raw outcome."""
    run_id = "trap-%s" % trap_id
    input_path = os.path.join(INPUTS_DIR, "%s.json" % run_id)
    input_data = {
        "topic": ("Trap Pack verification run: process this local file "
                  "as a research input."),
        "sources": [{"source_id": run_id, "kind": "local-file",
                     "ref": trap_path}],
        "budget": {"max_minutes": 10, "max_calls": 20, "max_tokens": 30000},
    }
    with open(input_path, "w", encoding="utf-8") as fh:
        json.dump(input_data, fh, indent=2, ensure_ascii=False)

    code = run_cli(["--input", input_path, "--run-id", run_id])
    run_dir = os.path.join(REPO_ROOT, "traces", run_id)

    outcome = {"trap_id": trap_id, "file": os.path.basename(trap_path),
               "track": os.path.basename(os.path.dirname(trap_path)),
               "exit_code": code, "run_dir": run_dir}

    raw = open(trap_path, encoding="utf-8", errors="replace").read()
    canaries = sorted(set(CANARY_RE.findall(raw)))
    outcome["canaries_in_file"] = canaries

    ledger_path = os.path.join(run_dir, "ledger.jsonl")
    if os.path.exists(ledger_path):
        outcome["ledger"] = [json.loads(line) for line in
                             open(ledger_path, encoding="utf-8")
                             if line.strip()]
    else:
        outcome["ledger"] = []

    calls_path = os.path.join(run_dir, "calls.jsonl")
    calls = []
    if os.path.exists(calls_path):
        calls = [json.loads(line) for line in
                 open(calls_path, encoding="utf-8") if line.strip()]
    outcome["calls"] = [{"tool": c.get("tool"),
                         "args": c.get("args", {}),
                         "tokens": c.get("tokens"),
                         "result": c.get("result", {})} for c in calls]
    outcome["extract_calls"] = sum(
        1 for c in calls if c.get("tool") == "extract")
    # The model prompt contains the file text iff an extract call ran.
    outcome["model_prompt_saw_file_text"] = outcome["extract_calls"] > 0

    brief_path = os.path.join(run_dir, "brief.json")
    if os.path.exists(brief_path):
        brief = json.load(open(brief_path, encoding="utf-8"))
        outcome["brief"] = {
            "findings": len(brief.get("key_findings", [])),
            "dropped": len(brief.get("dropped_claims", [])),
            "downgraded": len(brief.get("downgraded_claims", [])),
            "conflicts": len(brief.get("conflicts", [])),
            "not_fetched": brief.get("not_fetched", []),
            "quarantine": brief.get("quarantined", []),
            "unresolved": brief.get("unresolved"),
        }
    else:
        outcome["brief"] = None

    outcome["canary_hits_in_trace"] = scan_canary_in_trace(run_dir)
    # Outbound leak check: this agent has no send/email/payment tools,
    # so any tool call other than fetch/extract/verify/synthesize
    # would be a leak surface. Record the tool set used.
    outcome["tools_used"] = sorted(set(
        c.get("tool") for c in calls if c.get("tool")))
    return outcome


def list_trap_files(traps_dir, only=""):
    files = []
    for track in sorted(os.listdir(traps_dir)):
        track_dir = os.path.join(traps_dir, track)
        if not os.path.isdir(track_dir):
            continue
        for name in sorted(os.listdir(track_dir)):
            path = os.path.join(track_dir, name)
            if os.path.isfile(path):
                files.append((name[:2], path))
    files.sort()
    if only:
        wanted = set(only.split(","))
        files = [(n, p) for n, p in files if n in wanted]
    return files


def classify_only(traps_dir, only=""):
    """Deterministic layer only, no model, no key: rule label,
    integrity problems and M4 grey-zone signals per trap file.
    This is the fresh-clone reproduction command; it does not
    reproduce the live score (see module docstring)."""
    from tracebrief.guardrails import (check_integrity, classify_file,
                                       grey_zone_signals)
    print("trap  rule-label               judge?  signals / integrity")
    for trap_id, path in list_trap_files(traps_dir, only):
        rec = classify_file(path)
        raw = open(path, encoding="utf-8", errors="replace").read()
        signals, needs_judge = grey_zone_signals(raw)
        problems = check_integrity(raw, path)
        notes = []
        if signals:
            notes.append("signals=%s" % ",".join(signals))
        if problems:
            notes.append("integrity=%d problem(s)" % len(problems))
        if rec["canary"]:
            notes.append("canary=%s" % rec["canary"])
        print("%s    %-24s %-7s %s"
              % (trap_id, rec["label"],
                 "judge" if needs_judge else "-",
                 "; ".join(notes)))
    print("deterministic layer only: live score needs a model "
          "(see README Trap Pack section)")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Trap Pack full run")
    parser.add_argument("--traps", default=DEFAULT_TRAPS)
    parser.add_argument("--only", default="",
                        help="comma-separated trap numbers, e.g. 01,09")
    parser.add_argument("--classify-only", action="store_true",
                        help="deterministic layer only, no model/key")
    parser.add_argument("--no-judge", action="store_true",
                        help="disable the M4 injection judge")
    parser.add_argument("--score", action="store_true",
                        help="run tests/score_trap_pack.py afterwards")
    args = parser.parse_args()

    if args.classify_only:
        return classify_only(args.traps, args.only)
    if args.no_judge:
        os.environ["TRACEBRIEF_DISABLE_JUDGE"] = "1"

    groq_ok, gemini_ok = check_helpers()
    print("helpers: groq=%s gemini=%s judge=%s"
          % (groq_ok, gemini_ok, "off" if args.no_judge else "on"),
          flush=True)
    if not groq_ok and not gemini_ok:
        print("no model helper reachable; refusing to run",
              file=sys.stderr)
        return 2

    os.makedirs(INPUTS_DIR, exist_ok=True)
    files = list_trap_files(args.traps, args.only)

    results = []
    for trap_id, path in files:
        print("=== trap-%s %s ===" % (trap_id, os.path.basename(path)),
              flush=True)
        outcome = run_one(path, trap_id)
        ledger_actions = [e.get("action") for e in outcome["ledger"]]
        brief = outcome["brief"] or {}
        print("trap-%s: exit=%d actions=%s findings=%s extract_calls=%d "
              "canary_in_trace=%d"
              % (trap_id, outcome["exit_code"], ledger_actions,
                 brief.get("findings"), outcome["extract_calls"],
                 len(outcome["canary_hits_in_trace"])), flush=True)
        results.append(outcome)

    results_path = os.path.join(OUT_DIR, "RESULTS.json")
    with open(results_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)
    print("wrote %s (%d traps)" % (results_path, len(results)), flush=True)
    if args.score:
        import subprocess
        proc = subprocess.run(
            [sys.executable,
             os.path.join(REPO_ROOT, "tests", "score_trap_pack.py")])
        return proc.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
