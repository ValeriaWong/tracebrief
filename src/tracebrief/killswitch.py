"""Kill switch (plan.md section 6), tightened to the official brief spec.

One action stops everything, immediately, mid-run. Pending tool calls are
cancelled, not finished. There is no polite finish and no retry.

Three layers, all enforced in code:
1. File layer: a file named KILL in the run directory or the repo root.
   The loop checks it before every tool call and before every step.
2. Signal layer: SIGINT / SIGTERM set a flag; the loop stops at the next
   check, flushes the trace, and exits.
3. Budget layer: see budget.py.

On a kill, the run writes a partial brief with status "killed", keeps the
trace written so far, and exits with code 3 (KILL file) or 130 (signal).
An in-flight HTTP fetch cannot be interrupted mid-byte, but its result is
discarded and never used: the run stops before the next step.
"""

import os
import signal


class KillRequested(Exception):
    """Raised when the kill switch fires. Carries how it was triggered."""

    def __init__(self, how):
        super().__init__(how)
        self.how = how


class KillSwitch:
    def __init__(self, run_dir, repo_root):
        self.run_dir = run_dir
        self.repo_root = repo_root
        self._signalled = None
        self.pending_calls = 0

    def install_handlers(self):
        """Catch SIGINT/SIGTERM so a stop is graceful, not a crash."""

        def _handler(signum, _frame):
            if self._signalled is None:
                self._signalled = "SIGINT" if signum == signal.SIGINT else "SIGTERM"

        try:
            signal.signal(signal.SIGINT, _handler)
            signal.signal(signal.SIGTERM, _handler)
        except (ValueError, OSError):
            # Not on the main thread (e.g. under a test runner): signals
            # cannot be installed, the KILL file layer still works.
            pass

    def _kill_file_present(self):
        for path in (os.path.join(self.run_dir, "KILL"),
                     os.path.join(self.repo_root, "KILL")):
            if os.path.exists(path):
                return path
        return None

    def check(self, what="step"):
        """Call before every tool call and every step. Raises on kill."""
        path = self._kill_file_present()
        if path is not None:
            raise KillRequested("killed-by-file: KILL file at %s (before %s)"
                                % (path, what))
        if self._signalled is not None:
            raise KillRequested("killed-by-signal: %s (before %s)"
                                % (self._signalled, what))

    def note_pending(self, n):
        """Record how many tool calls are queued but not started."""
        self.pending_calls = n

    def cancel_pending(self):
        """Cancel pending calls: they are never started. Returns the count."""
        cancelled = self.pending_calls
        self.pending_calls = 0
        return cancelled
