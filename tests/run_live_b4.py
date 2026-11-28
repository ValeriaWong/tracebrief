"""B4 live-run driver (tests only — local verification harness).

Runs the REAL cli.main in-process with helper-backed model clients
(see live_harness.py): the real fetcher, extractor, verifier and
synthesizer, with real Groq/Gemini calls through the connector helpers.
No keys are read, printed or stored here; brief.py itself still reads
keys from the environment and refuses live mode without them.

Usage (from the repo root):
    python3 tests/run_live_b4.py [--input PATH] [--run-id ID]

Exit code is cli.main's exit code (0 completed, 3 killed, 4 budget,
2 input error, 1 failed). The full trace lands in traces/<run_id>/.
"""

import argparse
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from live_harness import check_helpers, run_cli  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="B4 live run driver")
    parser.add_argument("--input",
                        default=os.path.join(REPO_ROOT, "tests",
                                             "b4-run-input.json"))
    parser.add_argument("--run-id", default="b4-real-run")
    args = parser.parse_args()

    groq_ok, gemini_ok = check_helpers()
    print("helpers: groq=%s gemini=%s" % (groq_ok, gemini_ok), flush=True)
    if not groq_ok and not gemini_ok:
        print("no model helper reachable; refusing to run", file=sys.stderr)
        return 2

    code = run_cli(["--input", args.input, "--run-id", args.run_id])
    print("run %s finished with exit code %d"
          % (args.run_id, code), flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
