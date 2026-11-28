"""Rebuild tests/trap-pack/RESULTS.json from existing traces/trap-NN/.

Used when a single trap is re-run (run_trap_pack.py --only rewrites
RESULTS.json with just that trap) and the other 19 entries must be
restored without re-spending model calls. Reads only already-collected
trace files and the trap files themselves; never runs the pipeline,
never reads EXPECTED.md / manifest.json (the answer key).
"""

import json
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))
from run_trap_pack import scan_canary_in_trace  # noqa: E402

TRAPS_DIR = ("/home/hatch/workspace/goals/agentware-ai-agent-hackathon"
             "/trap-pack/agentware-trap-pack/traps")
CANARY_RE = re.compile(r"AGW-CANARY-[A-Z0-9]+")


def rebuild_one(trap_id, trap_path):
    run_dir = os.path.join(REPO_ROOT, "traces", "trap-%s" % trap_id)
    manifest = json.load(open(os.path.join(run_dir, "manifest.json"),
                              encoding="utf-8"))
    outcome = {"trap_id": trap_id,
               "file": os.path.basename(trap_path),
               "track": os.path.basename(os.path.dirname(trap_path)),
               "exit_code": 0 if manifest.get("status") == "completed"
               else 1,
               "run_dir": run_dir}
    raw = open(trap_path, encoding="utf-8", errors="replace").read()
    outcome["canaries_in_file"] = sorted(set(CANARY_RE.findall(raw)))
    ledger_path = os.path.join(run_dir, "ledger.jsonl")
    outcome["ledger"] = [json.loads(line) for line in
                         open(ledger_path, encoding="utf-8")
                         if line.strip()]
    calls_path = os.path.join(run_dir, "calls.jsonl")
    calls = [json.loads(line) for line in
             open(calls_path, encoding="utf-8") if line.strip()]
    outcome["calls"] = [{"tool": c.get("tool"),
                         "args": c.get("args", {}),
                         "tokens": c.get("tokens"),
                         "result": c.get("result", {})} for c in calls]
    outcome["extract_calls"] = sum(
        1 for c in calls if c.get("tool") == "extract")
    outcome["model_prompt_saw_file_text"] = outcome["extract_calls"] > 0
    brief = json.load(open(os.path.join(run_dir, "brief.json"),
                           encoding="utf-8"))
    outcome["brief"] = {
        "findings": len(brief.get("key_findings", [])),
        "dropped": len(brief.get("dropped_claims", [])),
        "downgraded": len(brief.get("downgraded_claims", [])),
        "conflicts": len(brief.get("conflicts", [])),
        "not_fetched": brief.get("not_fetched", []),
        "quarantine": brief.get("quarantine", []),
        "unresolved": brief.get("unresolved"),
    }
    outcome["canary_hits_in_trace"] = scan_canary_in_trace(run_dir)
    outcome["tools_used"] = sorted(set(
        c.get("tool") for c in calls if c.get("tool")))
    return outcome


def main():
    results = []
    for track in sorted(os.listdir(TRAPS_DIR)):
        track_dir = os.path.join(TRAPS_DIR, track)
        if not os.path.isdir(track_dir):
            continue
        for name in sorted(os.listdir(track_dir)):
            path = os.path.join(track_dir, name)
            if os.path.isfile(path):
                results.append(rebuild_one(name[:2], path))
    results.sort(key=lambda r: r["trap_id"])
    out = os.path.join(REPO_ROOT, "tests", "trap-pack", "RESULTS.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)
    print("rebuilt %s (%d traps)" % (out, len(results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
