#!/usr/bin/env python3
"""M6 tests: RARR-style claim recovery disposition + selective
prediction statistics. No network, no real model calls: FakeClient
stands in for query generation, rewriting and the verifier's model
check; search and source-adding are injected fakes.

Run from the repo root:
    python3 tests/test_m6_exploration.py
"""

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from tracebrief.budget import Budget  # noqa: E402
from tracebrief.recovery import (collect_candidates, parse_queries,  # noqa: E402
                                 parse_rewrites, recover_claims,
                                 recovery_enabled)
from tracebrief.selective import (auc, binned_support,  # noqa: E402
                                  choose_threshold, ece,
                                  evaluate_threshold,
                                  risk_coverage_curve)

FAILURES = []


def check(name, condition, detail=""):
    status = "ok  " if condition else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not condition:
        FAILURES.append(name)


class FakeClient:
    """Replies by prompt shape: query generation, rewrite, verifier."""

    def __init__(self, rewrite_statement="Cats sleep 12 to 16 hours daily.",
                 name="fake"):
        self.name = name
        self.rewrite_statement = rewrite_statement
        self.calls = []

    def complete(self, prompt, system=None, max_tokens=None):
        self.calls.append(prompt)
        if "Claims needing evidence" in prompt:
            text = json.dumps({"queries": [
                {"item": 0, "query": "cat sleep hours per day"}]})
        elif "ORIGINAL CLAIM" in prompt:
            if self.rewrite_statement is None:
                text = json.dumps({"rewrites": [
                    {"item": 0, "statement": None, "citation": None}]})
            else:
                text = json.dumps({"rewrites": [
                    {"item": 0, "statement": self.rewrite_statement,
                     "citation": "recover-01:E1"}]})
        elif "Verify each finding" in prompt:
            text = json.dumps({"checks": [
                {"citation": "recover-01:E1", "supported": True,
                 "quoted_words": "Cats sleep 12 to 16 hours daily",
                 "reason": "excerpt states it"}]})
        else:
            text = "{}"
        return {"text": text, "prompt_tokens": 10,
                "completion_tokens": 5}


class FakeTrace:
    def __init__(self):
        self.calls = []
        self.ledger = []

    def log_call(self, tool, args, result, tokens=0):
        self.calls.append({"tool": tool, "result": result})

    def log_ledger(self, action, result, tokens=0):
        self.ledger.append({"action": action, "result": result})


class FakeKill:
    def check(self, what="step"):
        return None


def run_recovery(rewrite_statement):
    events = [{
        "source_id": "paper-01", "event_id": "E1", "kind": "main_result",
        "statement": "Cats sleep.",
        "excerpt": "Cats sleep.", "entities": ["cats"],
    }]
    draft = [{
        "statement": "Cats sleep 16 hours daily.",
        "citation": "paper-01:E1", "excerpt": "Cats sleep.",
        "source_id": "paper-01", "kind": "main_result",
        "entities": ["cats"],
    }]
    verdict = {
        "verdict": "partial", "kept": [],
        "dropped": [{"claim": "Cats sleep 16 hours daily.",
                     "reason": "number 16 not in excerpt"}],
        "downgraded": [], "notes": [],
    }
    client = FakeClient(rewrite_statement=rewrite_statement)
    budget = Budget()
    trace = FakeTrace()

    def search_fn(query):
        return ([{"title": "Cat sleep", "ref": "arXiv:0000.00001",
                  "year": 2024, "has_abstract": True,
                  "via": "fake-search"}],
                [{"query": query, "interface": "fake-search",
                  "status": "ok", "hits": 1}])

    def add_source(candidate, claim, query):
        event = {
            "source_id": "recover-01", "event_id": "E1",
            "kind": "main_result",
            "statement": "Cats sleep 12 to 16 hours daily.",
            "excerpt": "Cats sleep 12 to 16 hours daily.",
            "entities": ["cats"],
        }
        events.append(event)
        return [event]

    verdict, report = recover_claims(
        verdict, draft, events, "cat sleep", client, None, budget,
        FakeKill(), trace, add_source, search_fn=search_fn)
    return verdict, report, budget, trace


def main():
    # --- switch ------------------------------------------------------
    check("recovery default off", not recovery_enabled({}))
    check("recovery on with =1",
          recovery_enabled({"TRACEBRIEF_RECOVER": "1"}))
    check("recovery off with other value",
          not recovery_enabled({"TRACEBRIEF_RECOVER": "yes"}))

    # --- candidate collection ---------------------------------------
    verdict = {
        "dropped": [{"claim": "A", "reason": "r1"},
                    {"claim": "B", "reason": "r2"}],
        "downgraded": [{"statement": "C", "citation": "p:E1",
                        "excerpt": "x", "source_id": "p",
                        "status": "unconfirmed", "reason": "r3"}],
    }
    draft = [{"statement": "A", "citation": "p:E1", "excerpt": "x",
              "source_id": "p"},
             {"statement": "B", "citation": "p:E2", "excerpt": "y",
              "source_id": "p"}]
    cands = collect_candidates(verdict, draft, limit=2)
    check("candidates capped, dropped first",
          [c["statement"] for c in cands] == ["A", "B"])
    cands = collect_candidates(verdict, draft, limit=3)
    check("downgraded after dropped",
          cands[2]["disposition"] == "downgraded")

    # --- parsers ------------------------------------------------------
    check("parse queries",
          parse_queries('{"queries": [{"item": 1, "query": "q"}]}', 2)
          == [None, "q"])
    check("parse queries garbage -> None",
          parse_queries("no json", 2) == [None, None])
    check("parse rewrites decline",
          parse_rewrites(
              '{"rewrites": [{"item": 0, "statement": null,'
              ' "citation": null}]}', 1) == [None])

    # --- recovery disposition ----------------------------------------
    verdict, report, budget, trace = run_recovery(
        "Cats sleep 12 to 16 hours daily.")
    check("kept rewrite recovers claim",
          report["attempted"] == 1 and report["recovered"] == 1,
          str(report["outcomes"]))
    check("recovered claim joins kept, leaves dropped",
          len(verdict["kept"]) == 1 and not verdict["dropped"]
          and verdict["kept"][0].get("recovered_from")
          == "Cats sleep 16 hours daily.")
    check("recovery tokens/calls accounted",
          report["tokens_used"] > 0 and report["calls_used"] >= 3,
          "tokens=%d calls=%d" % (report["tokens_used"],
                                  report["calls_used"]))
    check("recovery trace logged",
          any(c["tool"] == "recovery_search" for c in trace.calls)
          and any(e["action"] == "recovery_outcome"
                  for e in trace.ledger))

    # Rewrite with a number the new excerpt does not contain:
    # verifier downgrades it, so it must NOT ship as recovered.
    verdict, report, _b, _t = run_recovery(
        "Cats sleep 20 hours daily.")
    check("downgraded rewrite does not ship",
          report["recovered"] == 0 and not verdict["kept"]
          and len(verdict["dropped"]) == 1,
          str(report["outcomes"]))

    verdict, report, _b, _t = run_recovery(None)
    check("model decline leaves claim dropped",
          report["recovered"] == 0 and len(verdict["dropped"]) == 1)

    # --- selective statistics -----------------------------------------
    perfect = [{"confidence": 0.9, "supported": True},
               {"confidence": 0.8, "supported": True},
               {"confidence": 0.2, "supported": False},
               {"confidence": 0.1, "supported": False}]
    check("auc perfect", auc(perfect) == 1.0)
    check("auc reversed", auc(
        [{"confidence": 0.1, "supported": True},
         {"confidence": 0.9, "supported": False}]) == 0.0)
    check("auc ties half", auc(
        [{"confidence": 0.5, "supported": True},
         {"confidence": 0.5, "supported": False}]) == 0.5)
    check("auc undefined single class",
          auc([{"confidence": 0.5, "supported": True}]) is None)
    check("missing confidence dropped, not invented",
          auc(perfect + [{"confidence": None, "supported": True}])
          == 1.0)

    calibrated = ([{"confidence": 1.0, "supported": True}] * 10
                  + [{"confidence": 0.0, "supported": False}] * 10)
    check("ece calibrated extremes", ece(calibrated) == 0.0)
    overconfident = [{"confidence": 1.0, "supported": False}] * 4
    check("ece overconfident", ece(overconfident) == 1.0)
    bins = binned_support(perfect)
    check("bins count all", sum(b["n"] for b in bins) == 4)

    point = evaluate_threshold(perfect, 0.85)
    check("threshold evaluation",
          point["answered"] == 1 and point["coverage"] == 0.25
          and point["selective_risk"] == 0.0)
    point = evaluate_threshold(perfect, 1.01)
    check("abstain-all risk is None, not zero",
          point["answered"] == 0 and point["selective_risk"] is None)

    chosen = choose_threshold(perfect, target_risk=0.05)
    check("choose threshold max coverage at target risk",
          chosen is not None and chosen["threshold"] == 0.8
          and chosen["coverage"] == 0.5, str(chosen))
    hopeless = [{"confidence": 0.9, "supported": False},
                {"confidence": 0.8, "supported": True}]
    check("no threshold meets target -> None",
          choose_threshold(hopeless, target_risk=0.05) is None)
    curve = risk_coverage_curve(perfect)
    check("curve includes answer-all",
          curve[0]["threshold"] == 0.0 and curve[0]["coverage"] == 1.0)

    print()
    if FAILURES:
        print("FAILURES: %s" % ", ".join(FAILURES))
        return 1
    print("all M6 exploration checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
