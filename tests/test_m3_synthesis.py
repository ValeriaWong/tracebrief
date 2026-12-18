#!/usr/bin/env python3
"""M3 tests: direct answer, Likert conflict judgement, selective
answering. No network, no model calls: FakeClient stands in.

Run from the repo root:
    python3 tests/test_m3_synthesis.py
"""

import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from tracebrief.budget import Budget  # noqa: E402
from tracebrief.models import RateLimited  # noqa: E402
from tracebrief.render import render_brief  # noqa: E402
from tracebrief.synthesizer import (  # noqa: E402
    _candidate_pairs, build_direct_answer, classify_likert,
    judge_conflict_pairs, synthesize)

FAILURES = []


def check(name, condition, detail=""):
    status = "ok  " if condition else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not condition:
        FAILURES.append(name)


class FakeClient:
    def __init__(self, replies, name="fake"):
        self.name = name
        self.replies = list(replies)
        self.calls = []

    def complete(self, prompt, system=None, max_tokens=None):
        self.calls.append({"prompt": prompt, "system": system,
                           "max_tokens": max_tokens})
        if not self.replies:
            raise RateLimited("fake client out of replies")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeTrace:
    def __init__(self):
        self.calls = []
        self.ledger = []

    def log_call(self, tool, args, result, tokens=0):
        self.calls.append({"tool": tool, "result": result,
                           "tokens": tokens})

    def log_ledger(self, action, result, tokens=0):
        self.ledger.append({"action": action, "result": result})


class FakeKill:
    def check(self, what="step"):
        return None


def _finding(source_id, citation, statement, excerpt=None,
             status="kept", kind="main_result", entities=None):
    return {"source_id": source_id, "citation": citation,
            "statement": statement,
            "excerpt": excerpt if excerpt is not None else statement,
            "status": status, "reason": "", "kind": kind,
            "entities": entities or []}


def _reply(payload, prompt_tokens=100, completion_tokens=50):
    return {"text": json.dumps(payload),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens}


def main():
    # --- Likert bands --------------------------------------------------
    check("likert 9 confirmed", classify_likert(9) == "confirmed")
    check("likert 8 possible", classify_likert(8) == "possible")
    check("likert 6 possible", classify_likert(6) == "possible")
    check("likert 5 none", classify_likert(5) == "none")
    check("likert None unjudged", classify_likert(None) == "unjudged")

    # --- candidate generation: anchors, cap, dedupe --------------------
    paraphrase = [
        _finding("paper-01", "paper-01:E1",
                 "Attention cost grows with the square of the "
                 "sequence length."),
        _finding("paper-02", "paper-02:E1",
                 "Self-attention has O(N^2) time complexity in the "
                 "sequence length."),
    ]
    pairs = _candidate_pairs(paraphrase)
    check("complexity paraphrase is a candidate", len(pairs) == 1,
          "got %d" % len(pairs))
    if pairs:
        check("candidate carries anchor reason",
              any("complexity" in r for r in pairs[0][2]["reasons"]),
              str(pairs[0][2]))

    entity_pair = [
        _finding("paper-01", "paper-01:E1",
                 "Gorilla surpasses GPT-4 on writing API calls."),
        _finding("paper-02", "paper-02:E1",
                 "GPT-4 remains stronger than Gorilla at API calls."),
    ]
    check("shared entity is a candidate",
          len(_candidate_pairs(entity_pair)) == 1)

    many = []
    for i in range(8):
        many.append(_finding(
            "paper-%02d" % i, "paper-%02d:E1" % i,
            "Transformer accuracy on the benchmark is 90%."))
    capped = _candidate_pairs(many)
    check("candidate pairs capped at 10", len(capped) <= 10,
          "got %d" % len(capped))
    keys = [(a["citation"], b["citation"]) for a, b, _m in capped]
    check("candidate pairs deduped", len(keys) == len(set(keys)))
    check("candidate pairs cross-source only",
          all(a["source_id"] != b["source_id"] for a, b, _m in capped))

    same_q = [
        _finding("paper-01", "paper-01:E1",
                 "Retrieval improves domain answers noticeably."),
        _finding("paper-02", "paper-02:E1",
                 "Retrieval gains vanish on domain questions."),
    ]
    q_pairs = _candidate_pairs(
        same_q, sub_questions=["Does retrieval help domain answers?"])
    check("same sub-question pair is a candidate", len(q_pairs) == 1,
          "got %d" % len(q_pairs))

    # --- Likert judgement: confirmed / possible / none -----------------
    budget = Budget.from_input({})
    trace = FakeTrace()
    judge_reply = _reply({"pairs": [
        {"a": "paper-01:E1", "b": "paper-02:E1", "likert": 9,
         "point": "quadratic vs linear cost",
         "reason": "opposite growth rates"},
    ]})
    outcome = judge_conflict_pairs(
        FakeClient([judge_reply]), None,
        [(paraphrase[0], paraphrase[1], {"reasons": ["test"]})],
        budget, FakeKill(), trace)
    check("likert 9 confirms conflict",
          len(outcome["conflicts"]) == 1
          and outcome["conflicts"][0]["likert_score"] == 9)
    check("judgement summary counts",
          outcome["summary"]["candidate_pairs"] == 1
          and outcome["summary"]["judged_pairs"] == 1
          and outcome["summary"]["max_likert"] == 9)
    check("judgement charges tokens", budget.tokens_used == 150,
          "got %d" % budget.tokens_used)

    possible_reply = _reply({"pairs": [
        {"a": "paper-01:E1", "b": "paper-02:E1", "likert": 7,
         "point": "maybe different cost regimes",
         "reason": "scope unclear"},
    ]})
    outcome2 = judge_conflict_pairs(
        FakeClient([possible_reply]), None,
        [(paraphrase[0], paraphrase[1], {})],
        Budget.from_input({}), FakeKill(), FakeTrace())
    check("likert 7 is possible, not confirmed",
          len(outcome2["conflicts"]) == 0
          and len(outcome2["possible"]) == 1)

    agree_reply = _reply({"pairs": [
        {"a": "paper-01:E1", "b": "paper-02:E1", "likert": 1,
         "point": "", "reason": "same claim, different wording"},
    ]})
    outcome3 = judge_conflict_pairs(
        FakeClient([agree_reply]), None,
        [(paraphrase[0], paraphrase[1], {})],
        Budget.from_input({}), FakeKill(), FakeTrace())
    check("likert 1 is no conflict",
          outcome3["conflicts"] == [] and outcome3["possible"] == []
          and outcome3["summary"]["max_likert"] == 1)

    # --- direct answer: verifier drops unsupported ---------------------
    findings = [
        _finding("paper-01", "paper-01:E1",
                 "Emergent abilities appear sharply at larger scale.",
                 excerpt="Abilities appear sharply at larger scale "
                         "and are absent in smaller models."),
        _finding("paper-02", "paper-02:E1",
                 "Metric choice can make smooth gains look sharp.",
                 excerpt="Nonlinear metrics produce apparent sharp "
                         "transitions from smooth gains."),
        _finding("paper-03", "paper-03:E1",
                 "The survey finds definitions inconsistent.",
                 excerpt="Definitions of emergence are inconsistent "
                         "across the literature."),
    ]
    events = [{"source_id": f["source_id"],
               "event_id": f["citation"].split(":")[1],
               "excerpt": f["excerpt"]} for f in findings]
    grouped = [{"sub_question": "Are abilities emergent?",
                "findings": findings}]
    # Model generation: two supported sentences, one invented claim
    # citing a real finding whose excerpt does not support it.
    generation = _reply({"sentences": [
        {"text": "Emergent abilities appear sharply at larger scale.",
         "citation": "paper-01:E1", "confidence": 0.8},
        {"text": "Metric choice can make smooth gains look sharp.",
         "citation": "paper-02:E1", "confidence": 0.75},
        {"text": "Quantum computers caused the emergence effect.",
         "citation": "paper-03:E1", "confidence": 0.9},
    ]})
    # Verifier model check: supports the first two, rejects the third.
    verify_reply = _reply({"checks": [
        {"citation": "paper-01:E1", "supported": True,
         "quoted_words": "appear sharply at larger scale",
         "reason": "supported"},
        {"citation": "paper-02:E1", "supported": True,
         "quoted_words": "apparent sharp transitions",
         "reason": "supported"},
        {"citation": "paper-03:E1", "supported": False,
         "quoted_words": "", "reason": "excerpt says nothing about "
                                     "quantum computers"},
    ]})
    fake = FakeClient([generation, verify_reply])
    direct = build_direct_answer(
        "Are emergent abilities real?", findings, events, grouped,
        [], [], fake, None, Budget.from_input({}), FakeKill(),
        FakeTrace(), mock=False,
        sub_questions=["Are abilities emergent?"])
    check("direct answer ships supported sentences",
          len(direct["sentences"]) == 2,
          "got %d" % len(direct["sentences"]))
    check("direct answer drops unsupported sentence",
          len(direct["dropped"]) == 1
          and "Quantum" in direct["dropped"][0]["text"])
    check("dropped sentence not in direct text",
          "Quantum" not in direct["text"])
    check("direct sentences carry citations in text",
          "[paper-01:E1]" in direct["text"]
          and "[paper-02:E1]" in direct["text"])
    check("verbalised confidence recorded",
          direct["sentences"][0]["confidence"] == 0.8)
    check("direct status partial when a sentence dropped",
          direct["status"] == "partial")

    # All sentences dropped -> insufficient evidence, nothing invented.
    bad_generation = _reply({"sentences": [
        {"text": "Aliens designed the benchmark suite.",
         "citation": "paper-01:E1", "confidence": 0.99},
    ]})
    bad_verify = _reply({"checks": [
        {"citation": "paper-01:E1", "supported": False,
         "quoted_words": "", "reason": "not in excerpt"},
    ]})
    direct_bad = build_direct_answer(
        "Are emergent abilities real?", findings, events, grouped,
        [], [], FakeClient([bad_generation, bad_verify]), None,
        Budget.from_input({}), FakeKill(), FakeTrace(), mock=False)
    check("all dropped -> insufficient evidence",
          direct_bad["status"] == "insufficient_evidence"
          and direct_bad["sentences"] == []
          and "insufficient" in direct_bad["text"])

    # Mock direct answer: deterministic, cited, confidence None.
    direct_mock = build_direct_answer(
        "Are emergent abilities real?", findings, events, grouped,
        [], [], mock=True)
    check("mock direct answer ships cited sentences",
          len(direct_mock["sentences"]) >= 1
          and "[paper-01:E1]" in direct_mock["text"])
    check("mock confidence is None, not invented",
          all(s["confidence"] is None
              for s in direct_mock["sentences"]))

    # --- synthesize: selective counts + render -------------------------
    sub_questions = ["Are abilities emergent?",
                     "What role do metrics play?",
                     "What about quantum effects?"]
    result = synthesize(findings, events, mock=True,
                        topic="emergent abilities",
                        sub_questions=sub_questions, source_count=3)
    selective = result["selective_answering"]
    check("selective counts sum to total",
          selective["answered"] + selective["unresolved"]
          == selective["total"] == 3, str(selective))
    check("unresolved question counted",
          "What about quantum effects?" in selective[
              "unresolved_questions"], str(selective))
    check("synthesize carries direct answer",
          result["direct_answer"]["sentences"])
    check("mock judgement summary present",
          result["conflict_judgement"]["judged_pairs"] == 0)

    brief_md, brief_json = render_brief(
        "emergent abilities", events, [], [], [],
        {"sub_questions": sub_questions, "order": [],
         "token_split": {}, "skip": []},
        "mock", {"max_calls": 60}, 5, mock=True,
        findings=findings, dropped=[], downgraded=[],
        verdict={"verdict": "pass", "kept": findings, "dropped": [],
                 "downgraded": [], "notes": []},
        synthesis=result)
    check("brief opens with direct answer",
          brief_md.index("## Direct answer")
          < brief_md.index("## Overview"))
    check("brief shows selective counts line",
          "Sub-questions answered:" in brief_md
          and "unresolved (insufficient evidence):" in brief_md)
    check("brief json carries direct_answer",
          brief_json["direct_answer"]["sentences"])
    check("brief json carries selective_answering",
          brief_json["selective_answering"]["total"] == 3)
    check("brief json carries possible_disagreements",
          brief_json["possible_disagreements"] == [])

    # No-conflict honesty: mock synthesis over agreeing findings
    # reports zero confirmed conflicts.
    agree_findings = [
        _finding("paper-01", "paper-01:E1",
                 "Attention cost grows quadratically with length."),
        _finding("paper-02", "paper-02:E1",
                 "Attention cost grows quadratically as sequences "
                 "get longer."),
    ]
    agree_events = [{"source_id": f["source_id"], "event_id": "E1",
                     "excerpt": f["excerpt"]} for f in agree_findings]
    agree_result = synthesize(agree_findings, agree_events, mock=True,
                              topic="attention cost",
                              sub_questions=["How does cost grow?"],
                              source_count=2)
    check("agreeing findings report zero conflicts",
          agree_result["conflicts"] == []
          and agree_result["possible_disagreements"] == [])

    print()
    if FAILURES:
        print("FAILED: %s" % ", ".join(FAILURES))
        return 1
    print("all M3 synthesis checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
