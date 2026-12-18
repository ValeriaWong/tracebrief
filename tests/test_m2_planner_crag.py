#!/usr/bin/env python3
"""M2 unit tests: planner v2 parsing/fallback, CRAG thresholds and
state computation, search receipt shape. No network, no model calls:
fake clients with scripted replies, canned HTTP responses.

Run from the repo root:
    python3 tests/test_m2_planner_crag.py
"""

import json
import os
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from tracebrief import fetcher  # noqa: E402
from tracebrief.budget import Budget  # noqa: E402
from tracebrief.crag import (compute_states, corrective_targets,  # noqa: E402
                             excluded_sources, parse_evaluation,
                             state_for_score)
from tracebrief.killswitch import KillSwitch  # noqa: E402
from tracebrief.models import MockClient, ModelClient  # noqa: E402
from tracebrief.planner import make_plan, make_plan_v2  # noqa: E402
from tracebrief.trace import TraceWriter  # noqa: E402

FAILURES = []


def check(name, condition, detail=""):
    status = "ok  " if condition else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not condition:
        FAILURES.append(name)


class FakeClient(ModelClient):
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def complete(self, prompt, system=None, max_tokens=None):
        self.prompts.append(prompt)
        text = self.replies.pop(0) if self.replies else ""
        return {"text": text, "prompt_tokens": 10,
                "completion_tokens": 20}


def _rig():
    tmp = tempfile.mkdtemp()
    budget = Budget(max_minutes=30, max_calls=60, max_tokens=120000)
    kill = KillSwitch(tmp, tmp)
    trace = TraceWriter(tmp)
    return budget, kill, trace


RUN_INPUT = {
    "topic": "How reliable are LLM tool-calling agents?",
    "sources": [{"source_id": "paper-01", "ref": "arXiv:2302.04761",
                 "kind": "paper"}],
    "budget": {"max_tokens": 120000},
}

PERSPECTIVES_JSON = json.dumps({"perspectives": [
    {"name": "basic facts", "focus": "definitions"},
    {"name": "failure modes", "focus": "where tool calls break"},
    {"name": "benchmarks", "focus": "measured reliability"},
]})
QUESTIONS_JSON = json.dumps({"sub_questions": [
    {"question": "What error rates do tool-calling benchmarks report?",
     "perspective": "benchmarks", "reason": "quantify reliability",
     "search_queries": ["LLM tool calling benchmark error rate",
                        "function calling evaluation"]},
    {"question": "Which failure modes dominate in production?",
     "perspective": "failure modes", "reason": "taxonomy",
     "search_queries": ["LLM agent tool use failure modes"]},
    {"question": "How is tool calling defined and trained?",
     "perspective": "basic facts", "reason": "grounding",
     "search_queries": []},
    {"question": "What error rates do tool-calling benchmarks report?",
     "perspective": "benchmarks", "reason": "duplicate, must drop",
     "search_queries": ["dup"]},
]})


def test_planner_v2_happy():
    budget, kill, trace = _rig()
    client = FakeClient([PERSPECTIVES_JSON, QUESTIONS_JSON])
    plan = make_plan_v2(RUN_INPUT, client, None, budget, kill, trace)
    check("planner v2 used", plan["planner"].startswith("storm-v2"),
          plan["planner"])
    check("perspectives kept", len(plan["perspectives"]) == 3)
    check("sub-questions deduped to 3", len(plan["sub_questions"]) == 3,
          str(plan["sub_questions"]))
    details = plan["sub_question_details"]
    check("details carry perspective+reason+queries",
          details[0]["perspective"] == "benchmarks"
          and details[0]["reason"]
          and len(details[0]["search_queries"]) == 2)
    check("empty queries default to topic",
          details[2]["search_queries"] == [RUN_INPUT["topic"]])
    check("budget charged 2 calls + tokens",
          budget.calls_used == 2 and budget.tokens_used == 60,
          "calls=%d tokens=%d" % (budget.calls_used, budget.tokens_used))
    check("no fallback reason", "planner_fallback_reason" not in plan)


def test_planner_fallbacks():
    budget, kill, trace = _rig()
    client = FakeClient(["not json at all"])
    plan = make_plan_v2(RUN_INPUT, client, None, budget, kill, trace)
    check("garbage reply falls back to template",
          plan["planner"].startswith("mock-template")
          and "planner_fallback_reason" in plan,
          plan.get("planner_fallback_reason", ""))

    budget, kill, trace = _rig()
    client = FakeClient([PERSPECTIVES_JSON,
                         json.dumps({"sub_questions": [
                             {"question": "only one",
                              "perspective": "benchmarks"}]})])
    plan = make_plan_v2(RUN_INPUT, client, None, budget, kill, trace)
    check("too few sub-questions falls back",
          "planner_fallback_reason" in plan)

    budget, kill, trace = _rig()
    plan = make_plan_v2(RUN_INPUT, MockClient(), None, budget, kill,
                        trace, mock=True)
    template = make_plan(RUN_INPUT)
    check("mock mode is template, zero calls",
          plan["sub_questions"] == template["sub_questions"]
          and budget.calls_used == 0)


def test_crag_thresholds_and_states():
    check("state thresholds",
          state_for_score(10) == "correct"
          and state_for_score(7) == "correct"
          and state_for_score(6) == "ambiguous"
          and state_for_score(4) == "ambiguous"
          and state_for_score(3) == "incorrect"
          and state_for_score(0) == "incorrect"
          and state_for_score(None) == "incorrect")
    details = [{"question": "q0"}, {"question": "q1"},
               {"question": "q2"}, {"question": "q3"}]
    evaluations = {
        "paper-01": {"score": 9, "covers": [0, 1]},
        "paper-02": {"score": 5, "covers": [1]},
        "paper-03": {"score": 2, "covers": [2]},
        "paper-04": {"score": None, "covers": []},
    }
    states = compute_states(details, evaluations)
    check("states from best covering score",
          [s["state"] for s in states]
          == ["correct", "correct", "incorrect", "incorrect"],
          str([(s["best_score"], s["state"]) for s in states]))
    check("excluded = score below floor only",
          excluded_sources(evaluations) == ["paper-03"])
    check("corrective targets worst first, capped",
          corrective_targets(states) == [3, 2],
          str(corrective_targets(states)))


def test_parse_evaluation():
    text = ('[{"source_id": "paper-01", "score": 8, "covers": [0, 9]},'
            ' {"source_id": "unknown", "score": 1, "covers": []},'
            ' {"source_id": "paper-02", "score": "high", "covers": []}]')
    ev = parse_evaluation(text, ["paper-01", "paper-02"], 3)
    check("parse keeps known, clamps covers",
          ev["paper-01"] == {"score": 8, "covers": [0]})
    check("unparseable score stays ungraded",
          ev["paper-02"]["score"] is None)
    try:
        parse_evaluation("no list here", ["paper-01"], 3)
        check("garbage raises", False)
    except ValueError:
        check("garbage raises", True)


ARXIV_ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2307.16789v3</id>
<title>ToolLLM: Facilitating Large Language Models</title>
<published>2023-07-31T00:00:00Z</published>
<summary>Tool use is important.</summary></entry>
<entry><id>http://arxiv.org/abs/2401.00001v1</id>
<title>No Abstract Paper</title>
<published>2024-01-01T00:00:00Z</published>
<summary></summary></entry>
</feed>"""

OPENALEX_JSON = json.dumps({"results": [
    {"title": "ToolLLM duplicate", "publication_year": 2023,
     "doi": "https://doi.org/10.48550/arXiv.2307.16789",
     "abstract_inverted_index": {"Tool": [0]}},
    {"title": "A DOI Paper", "publication_year": 2024,
     "doi": "https://doi.org/10.1000/xyz123",
     "abstract_inverted_index": None},
    {"title": "No DOI Paper", "publication_year": 2024,
     "doi": None, "abstract_inverted_index": {"x": [0]}},
]}).encode("utf-8")


def test_search_receipts():
    calls = []

    def fake_http_get(url, timeout=30):
        calls.append(url)
        if "export.arxiv.org" in url:
            return ARXIV_ATOM
        if "api.openalex.org" in url:
            return OPENALEX_JSON
        raise AssertionError("unexpected url %s" % url)

    original = fetcher._http_get
    fetcher._http_get = fake_http_get
    fetcher._last_arxiv_call = 0.0
    try:
        candidates, receipts = fetcher.search_sources("tool calling")
    finally:
        fetcher._http_get = original
    check("search receipts per interface",
          [(r["interface"], r["status"], r["hits"]) for r in receipts]
          == [("arxiv-search", "ok", 2), ("openalex-search", "ok", 2)],
          str(receipts))
    refs = [c["ref"] for c in candidates]
    check("candidates deduped, version stripped, no-doi skipped",
          refs == ["arXiv:2307.16789", "arXiv:2401.00001",
                   "DOI:10.1000/xyz123"]
          or set(refs) == {"arXiv:2307.16789", "arXiv:2401.00001",
                           "DOI:10.1000/xyz123"},
          str(refs))
    check("abstract-bearing candidates first",
          candidates[0]["has_abstract"] is True)
    check("candidate shape",
          all(set(c) == {"title", "ref", "year", "has_abstract", "via"}
              for c in candidates))

    def failing_http_get(url, timeout=30):
        raise OSError("network down")

    fetcher._http_get = failing_http_get
    try:
        candidates, receipts = fetcher.search_sources("anything")
    finally:
        fetcher._http_get = original
    check("all interfaces fail -> empty + failed receipts, no raise",
          candidates == [] and len(receipts) == 3
          and all(r["status"] == "failed" for r in receipts),
          str(receipts))


def test_receipt_origin():
    source = {"source_id": "self-01", "ref": "arXiv:2307.16789",
              "kind": "paper", "origin": "self-added",
              "added_for": "q?", "search_query": "tool calling"}
    receipt = fetcher._receipt(source, "ok", "https://arxiv.org", 10)
    check("receipt carries self-added provenance",
          receipt.get("origin") == "self-added"
          and receipt.get("added_for") == "q?"
          and receipt.get("search_query") == "tool calling")
    plain = fetcher._receipt(
        {"source_id": "paper-01", "ref": "arXiv:1", "kind": "paper"},
        "ok", "u", 1)
    check("plain receipt has no origin fields", "origin" not in plain)


def main():
    test_planner_v2_happy()
    test_planner_fallbacks()
    test_crag_thresholds_and_states()
    test_parse_evaluation()
    test_search_receipts()
    test_receipt_origin()
    if FAILURES:
        print("FAILURES: %s" % ", ".join(FAILURES))
        return 1
    print("ALL GREEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
