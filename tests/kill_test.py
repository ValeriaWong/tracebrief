"""Kill-switch live test (tests only — local verification harness).

Runs a real 3-paper live run as a subprocess (helper-backed models),
drops a KILL file into the run directory mid-run, and checks:
  - exit code 3 (killed)
  - a partial brief is preserved (brief.md exists, fewer findings than
    a full run, verdict not 'completed')
  - status.json says killed, with tokens/cost-so-far recorded
  - no tool call STARTED after the KILL file was written (pending
    calls cancelled, not completed). The one call already in flight
    when KILL lands may finish its helper subprocess, but its result
    is discarded — the trace must show no extract/verify call starting
    after the kill moment.

Usage (from the repo root):
    python3 tests/kill_test.py [--input PATH] [--run-id ID]
"""

import argparse
import json
import os
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT_DEFAULT = os.path.join(REPO_ROOT, "tests", "kill-test-input.json")


def wait_for(predicate, timeout=120, interval=0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value is not None:
            return value
        time.sleep(interval)
    return None


def main():
    parser = argparse.ArgumentParser(description="Kill-switch live test")
    parser.add_argument("--input", default=INPUT_DEFAULT)
    parser.add_argument("--run-id", default="b4-kill-test")
    args = parser.parse_args()

    if not os.path.exists(args.input):
        with open(args.input, "w", encoding="utf-8") as fh:
            json.dump({
                "topic": "Kill-switch test run.",
                "sources": [
                    {"source_id": "paper-01", "kind": "paper",
                     "ref": "arXiv:1706.03762"},
                    {"source_id": "paper-02", "kind": "paper",
                     "ref": "arXiv:1810.04805"},
                    {"source_id": "paper-03", "kind": "paper",
                     "ref": "arXiv:2005.14165"},
                ],
                "budget": {"max_minutes": 10, "max_calls": 20,
                           "max_tokens": 60000},
            }, fh, indent=2)
        print("wrote %s" % args.input, flush=True)

    run_dir = os.path.join(REPO_ROOT, "traces", args.run_id)
    proc = subprocess.Popen(
        [sys.executable, os.path.join(REPO_ROOT, "tests", "run_live_b4.py"),
         "--input", args.input, "--run-id", args.run_id],
        cwd=REPO_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)

    def run_started():
        path = os.path.join(run_dir, "status.json")
        if not os.path.exists(path):
            return None
        try:
            status = json.load(open(path, encoding="utf-8"))
        except ValueError:
            return None
        return status if status.get("step_index", 0) >= 3 else None

    status = wait_for(run_started, timeout=120)
    if status is None:
        proc.kill()
        print("FAIL: run did not reach step 3 in time", flush=True)
        return 1
    print("run reached step %s (%s); dropping KILL"
          % (status.get("step_index"), status.get("step")), flush=True)

    kill_path = os.path.join(run_dir, "KILL")
    kill_time = time.time()
    with open(kill_path, "w", encoding="utf-8") as fh:
        fh.write("killed by tests/kill_test.py\n")
    print("KILL written at %.1f" % kill_time, flush=True)

    try:
        out, _ = proc.communicate(timeout=180)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
        print("FAIL: run did not stop after KILL", flush=True)
        print(out[-2000:])
        return 1
    print(out[-1500:], flush=True)
    print("exit code: %d" % proc.returncode, flush=True)

    checks = {}
    checks["exit_code_is_3"] = proc.returncode == 3
    status_path = os.path.join(run_dir, "status.json")
    final_status = json.load(open(status_path, encoding="utf-8")) \
        if os.path.exists(status_path) else {}
    checks["status_is_killed"] = final_status.get("status") == "killed"
    checks["tokens_recorded"] = final_status.get("tokens_used", 0) > 0
    checks["cost_field_present"] = "cost_so_far_usd" in final_status
    brief_path = os.path.join(run_dir, "brief.md")
    checks["partial_brief_exists"] = os.path.exists(brief_path)
    brief = {}
    brief_path_json = os.path.join(run_dir, "brief.json")
    if os.path.exists(brief_path_json):
        brief = json.load(open(brief_path_json, encoding="utf-8"))
    checks["brief_not_completed"] = \
        brief.get("verdict") != "completed" or \
        len(brief.get("key_findings", [])) < 15
    calls = [json.loads(line) for line in
             open(os.path.join(run_dir, "calls.jsonl"), encoding="utf-8")
             if line.strip()]
    # Call entries carry an ISO UTC "time" field; nothing may start
    # after the KILL file's timestamp.
    kill_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                             time.gmtime(kill_time))
    after_kill = [c for c in calls
                  if (c.get("time") or "") > kill_iso]
    checks["no_tool_call_started_after_kill"] = len(after_kill) == 0
    checks["findings"] = len(brief.get("key_findings", []))
    checks["tokens_used"] = final_status.get("tokens_used")
    checks["calls_after_kill"] = [c.get("tool") for c in after_kill]

    print(json.dumps(checks, indent=2), flush=True)
    failed = [k for k, v in checks.items()
              if v is False and k not in ("findings", "tokens_used",
                                          "calls_after_kill")]
    if failed:
        print("FAIL: %s" % failed, flush=True)
        return 1
    print("KILL-SWITCH LIVE TEST PASSED", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
