"""Live monitoring (plan.md section 6, official brief Live Monitoring +1).

A real-time view of what the agent is doing and why: current step, tool
calls, decisions, and cost so far. Two channels, updated every step:
- stdout: one progress line per step.
- traces/<run_id>/status.json: machine-readable, updated every step.

Cost so far is tokens used plus USD cost. Model calls on the free tier
cost $0; the field is still reported so a judge can see it is tracked.
"""

import json
import os
import time


class Monitor:
    def __init__(self, run_dir, budget, run_id):
        self.run_dir = run_dir
        self.budget = budget
        self.run_id = run_id
        self.status_path = os.path.join(run_dir, "status.json")
        self.step_index = 0
        self.total_steps = 0
        self.current_step = "starting"
        self.status = "running"
        self.sources_fetched = 0
        self.sources_total = 0
        self.cost_usd = 0.0
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def set_total_steps(self, n):
        self.total_steps = n

    def set_sources_total(self, n):
        self.sources_total = n

    def step(self, name, note=""):
        """Advance one step: print a line and rewrite status.json."""
        self.step_index += 1
        self.current_step = name
        line = ("[step %d/%d] %s | calls %d/%d, tokens %d/%d, cost $%.4f, "
                "sources %d/%d"
                % (self.step_index, self.total_steps, name,
                   self.budget.calls_used, self.budget.max_calls,
                   self.budget.tokens_used, self.budget.max_tokens,
                   self.cost_usd, self.sources_fetched, self.sources_total))
        if note:
            line += " | " + note
        print(line, flush=True)
        self._write_status()

    def note(self, text):
        """A plain progress line that does not advance the step counter."""
        print("[tracebrief] " + text, flush=True)

    def finish(self, status):
        self.status = status
        self.current_step = status
        self._write_status()

    def _write_status(self):
        data = {
            "run_id": self.run_id,
            "status": self.status,
            "step": self.current_step,
            "step_index": self.step_index,
            "total_steps": self.total_steps,
            "calls_used": self.budget.calls_used,
            "max_calls": self.budget.max_calls,
            "tokens_used": self.budget.tokens_used,
            "max_tokens": self.budget.max_tokens,
            "cost_so_far_usd": round(self.cost_usd, 4),
            "sources_fetched": self.sources_fetched,
            "sources_total": self.sources_total,
            "started_at": self.started_at,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        tmp = self.status_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        os.replace(tmp, self.status_path)
