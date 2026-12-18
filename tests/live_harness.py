"""LOCAL VERIFICATION HARNESS (tests only — NOT part of the shipped agent).

Problem: no session in this environment has API keys in its environment
(keys live in the secure vault as registered connectors; brief.py
correctly reads GROQ_API_KEY / GEMINI_API_KEY from the environment and
refuses live mode without them). The shipped agent must stay that way:
judges supply their own keys.

For local verification only (B4), this harness drives the REAL pipeline
in-process — the real cli.main, the real extractor/verifier/synthesizer
— with model clients backed by the documented connector helpers
(custom.groq / custom.gemini bin/*.py chat), which call the real models
with vault keys. The helpers never print a key; this module never sees
one, never writes one, and never logs one.

Rules:
- This file lives in tests/ only. Nothing in src/ imports it, and src/
  never shells out to the helpers.
- The monkeypatch (run_cli) replaces tracebrief.cli's select_client /
  select_clients for the duration of one in-process run.
- Every run driven through here is labelled in its manifest (model
  "groq" / "gemini" via the helper) and in tests/live-validation-b4.md,
  so a reader can tell exactly how it was produced.
"""

import json
import os
import subprocess
import sys

from tracebrief.models import ModelClient

# Helper locations are machine-specific (this harness is local-only).
# Override with TRACEBRIEF_GROQ_HELPER / TRACEBRIEF_GEMINI_HELPER on
# another machine; the defaults are this workspace's connector paths.
GROQ_HELPER = os.environ.get(
    "TRACEBRIEF_GROQ_HELPER",
    "/home/hatch/workspace/custom-connectors/custom.groq/bin/groq.py")
GEMINI_HELPER = os.environ.get(
    "TRACEBRIEF_GEMINI_HELPER",
    "/home/hatch/workspace/custom-connectors/custom.gemini/bin/gemini.py")
GROQ_MODEL = "openai/gpt-oss-120b"
GEMINI_MODEL = "gemini-3.5-flash-lite"


class HelperClient(ModelClient):
    """A ModelClient that shells out to a connector helper CLI.

    The helper prints JSON: {"model", "reply", "usage"}. Groq usage
    carries prompt_tokens / completion_tokens; Gemini usageMetadata
    carries promptTokenCount / candidatesTokenCount. A helper failure
    (non-zero exit, bad JSON, timeout) raises, so
    complete_with_fallback falls back to the backup client exactly as
    it does for a direct API failure.
    """

    def __init__(self, helper, model, name):
        self.helper = helper
        self.model = model
        self.name = name

    def complete(self, prompt, system=None, max_tokens=None):
        # The helper chat takes one user prompt (no system role), so the
        # system text is prepended — the same merge GeminiClient does
        # in models.py for the REST API.
        full = (system + "\n\n" + prompt) if system else prompt
        cmd = [sys.executable, self.helper, "chat",
               "--model", self.model,
               "--prompt", full,
               "--max-tokens", str(max_tokens or 4096)]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=240)
        if proc.returncode != 0:
            raise RuntimeError(
                "helper %s failed rc=%d: %s"
                % (self.name, proc.returncode,
                   proc.stderr.strip()[:300]))
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            raise RuntimeError(
                "helper %s returned non-JSON output: %s"
                % (self.name, proc.stdout[:200]))
        usage = data.get("usage") or {}
        prompt_tokens = usage.get(
            "prompt_tokens", usage.get("promptTokenCount", 0))
        completion_tokens = usage.get(
            "completion_tokens", usage.get("candidatesTokenCount", 0))
        return {"text": data.get("reply") or "",
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens}


def make_clients():
    """(primary, backup): Groq gpt-oss-120b, Gemini 3.5-flash-lite."""
    return (HelperClient(GROQ_HELPER, GROQ_MODEL, "groq"),
            HelperClient(GEMINI_HELPER, GEMINI_MODEL, "gemini"))


def check_helpers():
    """One cheap call per helper (models list) to prove access before a
    long run. Returns (groq_ok, gemini_ok)."""
    results = []
    for helper in (GROQ_HELPER, GEMINI_HELPER):
        try:
            proc = subprocess.run(
                [sys.executable, helper, "models"],
                capture_output=True, text=True, timeout=120)
            data = json.loads(proc.stdout) if proc.returncode == 0 else {}
            results.append(bool(data.get("models")))
        except Exception:
            results.append(False)
    return tuple(results)


def run_cli(argv):
    """Run the real cli.main with helper-backed clients.

    Monkeypatches tracebrief.cli.select_client / select_clients (the
    names cli.main looks up) for this call only. Returns cli.main's
    exit code. src/ is untouched by this patch.
    """
    import tracebrief.cli as cli

    primary, backup = make_clients()
    cli.select_client = lambda: primary
    cli.select_clients = lambda: (primary, backup)
    return cli.main(argv)
