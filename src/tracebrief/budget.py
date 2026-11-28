"""Hard budget enforcement (plan.md section 2 and section 6, layer 3).

The budget is part of the run input: max minutes, max tool calls, max
tokens. Any limit reached stops the run. Budget exhaustion is a normal
stop, not a failure: the run still writes a partial brief that says what
was not finished.
"""

import time


class BudgetExceeded(Exception):
    """Raised when a hard budget limit is hit. Carries the reason."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class Budget:
    def __init__(self, max_minutes=30, max_calls=60, max_tokens=120000):
        self.max_minutes = max_minutes
        self.max_calls = max_calls
        self.max_tokens = max_tokens
        self.started_at = time.time()
        self.calls_used = 0
        self.tokens_used = 0

    @classmethod
    def from_input(cls, budget_dict):
        budget_dict = budget_dict or {}
        return cls(
            max_minutes=budget_dict.get("max_minutes", 30),
            max_calls=budget_dict.get("max_calls", 60),
            max_tokens=budget_dict.get("max_tokens", 120000),
        )

    def elapsed_minutes(self):
        return (time.time() - self.started_at) / 60.0

    def check(self, what="step"):
        """Raise BudgetExceeded if any limit is hit. Call before a step."""
        if self.elapsed_minutes() >= self.max_minutes:
            raise BudgetExceeded(
                "budget exhausted: max_minutes %s reached before %s"
                % (self.max_minutes, what)
            )
        if self.calls_used >= self.max_calls:
            raise BudgetExceeded(
                "budget exhausted: max_calls %s reached before %s"
                % (self.max_calls, what)
            )
        if self.tokens_used >= self.max_tokens:
            raise BudgetExceeded(
                "budget exhausted: max_tokens %s reached before %s"
                % (self.max_tokens, what)
            )

    def spend_call(self, n=1):
        self.calls_used += n

    def spend_tokens(self, n):
        self.tokens_used += n

    def summary(self):
        return {
            "max_minutes": self.max_minutes,
            "max_calls": self.max_calls,
            "max_tokens": self.max_tokens,
            "elapsed_minutes": round(self.elapsed_minutes(), 2),
            "calls_used": self.calls_used,
            "tokens_used": self.tokens_used,
        }
