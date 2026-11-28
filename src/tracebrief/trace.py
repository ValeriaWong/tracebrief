"""Trace and audit trail (plan.md section 3 and section 6).

Every run writes traces/<run_id>/:
- manifest.json: input, budget, model, start/end time, exit status.
- calls.jsonl: every tool call (time, tool, arguments summary, result
  summary, tokens). One line per call.
- sources.json: one fetch receipt per source.
- events.json: extracted events (B1: mock adapter; B2: real extractor).
- brief.md / brief.json: the briefing.
- ledger.jsonl: append-only audit log, one event per line. Nothing is
  ever rewritten or deleted; a resume appends, it does not overwrite.
"""

import json
import os
import time


def _utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write_json_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
    os.replace(tmp, path)


class TraceWriter:
    def __init__(self, run_dir):
        self.run_dir = run_dir
        self.manifest_path = os.path.join(run_dir, "manifest.json")
        self.calls_path = os.path.join(run_dir, "calls.jsonl")
        self.sources_path = os.path.join(run_dir, "sources.json")
        self.events_path = os.path.join(run_dir, "events.json")
        self.brief_path = os.path.join(run_dir, "brief.md")
        self.brief_json_path = os.path.join(run_dir, "brief.json")
        self.ledger_path = os.path.join(run_dir, "ledger.jsonl")
        self._manifest = None

    def write_manifest(self, run_input, model, run_id):
        self._manifest = {
            "run_id": run_id,
            "topic": run_input.get("topic"),
            "sources_requested": run_input.get("sources", []),
            "budget": run_input.get("budget", {}),
            "model": model,
            "started_at": _utc_now(),
            "ended_at": None,
            "status": "running",
            "exit_reason": None,
        }
        _write_json_atomic(self.manifest_path, self._manifest)

    def finish_manifest(self, status, exit_reason):
        if self._manifest is None:
            return
        self._manifest["status"] = status
        self._manifest["exit_reason"] = exit_reason
        self._manifest["ended_at"] = _utc_now()
        _write_json_atomic(self.manifest_path, self._manifest)

    def log_call(self, tool, args_summary, result_summary, tokens=0):
        entry = {
            "time": _utc_now(),
            "tool": tool,
            "args": args_summary,
            "result": result_summary,
            "tokens": tokens,
        }
        with open(self.calls_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def log_ledger(self, action, result, tokens=0):
        entry = {
            "time": _utc_now(),
            "action": action,
            "result": result,
            "tokens": tokens,
        }
        with open(self.ledger_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def write_sources(self, receipts):
        _write_json_atomic(self.sources_path, receipts)

    def write_events(self, events):
        _write_json_atomic(self.events_path, events)

    def write_brief(self, brief_md, brief_json):
        tmp = self.brief_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(brief_md)
        os.replace(tmp, self.brief_path)
        _write_json_atomic(self.brief_json_path, brief_json)
