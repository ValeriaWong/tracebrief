#!/usr/bin/env python3
"""B2 tests: real extractor + full verifier (no network, no model calls).

Run from the repo root:

    python3 tests/test_extractor_verifier.py

A FakeClient stands in for the model: it returns canned replies from a
queue, so every model behaviour (valid JSON, unparsable output, empty
reply, rate limit, kill) is exercised deterministically. The real-model
validation lives separately in tests/live_extraction_paper-*.json
(prompts + raw Groq/Gemini replies + hand checks, recorded 2026-11-28).

Exit 0 only if every check passes.
"""

import json
import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from tracebrief.budget import Budget  # noqa: E402
from tracebrief.extractor import (  # noqa: E402
    build_extractor_prompt, extract_events)
from tracebrief.guardrails import classify_text  # noqa: E402
from tracebrief.killswitch import KillRequested, KillSwitch  # noqa: E402
from tracebrief.models import RateLimited  # noqa: E402
from tracebrief.render import build_findings, render_brief  # noqa: E402
from tracebrief.trace import TraceWriter  # noqa: E402
from tracebrief.verifier import verify_findings  # noqa: E402

FAILURES = []


def check(name, condition, detail=""):
    status = "ok  " if condition else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not condition:
        FAILURES.append(name)


class FakeClient:
    """Canned model client. replies is a list of dicts or exceptions,
    consumed in order; every call is recorded."""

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
    """TraceWriter stub: records calls and ledger entries in memory."""

    def __init__(self):
        self.calls = []
        self.ledger = []

    def log_call(self, tool, args, result, tokens=0):
        self.calls.append({"tool": tool, "result": result, "tokens": tokens})

    def log_ledger(self, action, result, tokens=0):
        self.ledger.append({"action": action, "result": result})


ABSTRACT = (
    "We propose the Transformer, a model architecture eschewing "
    "recurrence and relying entirely on an attention mechanism to draw "
    "global dependencies between input and output. The Transformer "
    "allows for significantly more parallelization and can reach a new "
    "state of the art in translation quality after being trained for as "
    "little as twelve hours on eight P100 GPUs. We achieve 28.4 BLEU on "
    "the WMT 2014 English-to-German translation task, improving over the "
    "existing best results, including ensembles, by over 2 BLEU."
)
CONTENT = {"title": "Attention Is All You Need",
           "authors": ["Ashish Vaswani"], "year": 2017, "text": ABSTRACT,
           "kind": "paper"}

BERT_ABSTRACT = (
    "We introduce a new language representation model called BERT, "
    "which stands for Bidirectional Encoder Representations from "
    "Transformers. Unlike recent language representation models, BERT "
    "is designed to pre-train deep bidirectional representations from "
    "unlabeled text by jointly conditioning on both left and right "
    "context in all layers. As a result, the pre-trained BERT model "
    "can be fine-tuned with just one additional output layer to create "
    "state-of-the-art models for a wide range of tasks."
)
BERT_CONTENT = {"title": "BERT: Pre-training of Deep Bidirectional "
                         "Transformers for Language Understanding",
                "authors": ["Jacob Devlin"], "year": 2018,
                "text": BERT_ABSTRACT, "kind": "paper"}

GOOD_REPLY = {
    "text": json.dumps({
        "source_id": "paper-01",
        "events": [
            {"event_id": "E1", "kind": "research_question",
             "statement": "Can a model rely entirely on attention, without recurrence?",
             "entities": ["Transformer", "attention mechanism"],
             "excerpt": "We propose the Transformer, a model architecture eschewing recurrence and relying entirely on an attention mechanism to draw global dependencies between input and output.",
             "excerpt_offset": "abstract, first sentence"},
            {"event_id": "E2", "kind": "method",
             "statement": "The Transformer draws global dependencies with attention only.",
             "entities": ["Transformer", "attention mechanism"],
             "excerpt": "We propose the Transformer, a model architecture eschewing recurrence and relying entirely on an attention mechanism to draw global dependencies between input and output.",
             "excerpt_offset": "abstract, first sentence"},
            {"event_id": "E3", "kind": "main_result",
             "statement": "The model reaches 28.4 BLEU on WMT 2014 English-to-German, over 2 BLEU above the previous best.",
             "entities": ["WMT 2014", "BLEU"],
             "excerpt": "We achieve 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU.",
             "excerpt_offset": "abstract, last sentence"},
            {"event_id": "E4", "kind": "limitation",
             "statement": "Training still needs eight P100 GPUs for twelve hours.",
             "entities": ["P100 GPUs", "twelve hours"],
             "excerpt": "The Transformer allows for significantly more parallelization and can reach a new state of the art in translation quality after being trained for as little as twelve hours on eight P100 GPUs.",
             "excerpt_offset": "abstract, second sentence"},
        ],
        "note": "", "suspicious_input": ""}),
    "prompt_tokens": 400, "completion_tokens": 300}


def _run_dir():
    import tempfile
    path = tempfile.mkdtemp(prefix="tracebrief-b2-test-")
    return path


def main():
    # 1: extractor parses model JSON; excerpts are verbatim.
    fake = FakeClient([dict(GOOD_REPLY)])
    kill = KillSwitch(_run_dir(), REPO_ROOT)
    trace = FakeTrace()
    budget = Budget()
    events, notes, tokens = extract_events(
        fake, None, "paper-01", CONTENT, budget, kill, trace)
    check("extractor returns 4 events", len(events) == 4,
          "events=%d notes=%s" % (len(events), notes))
    check("extractor charges tokens", tokens == 700 and
          budget.tokens_used == 700, "tokens=%d" % tokens)
    check("all excerpts verbatim in abstract",
          all(e["excerpt"] in ABSTRACT for e in events))
    check("kinds cover question/method/result/limitation",
          {e["kind"] for e in events} == {
              "research_question", "method", "main_result", "limitation"})
    check("entities 2-4 per event",
          all(2 <= len(e["entities"]) <= 4 for e in events))
    check("extractor asks for generous tokens",
          fake.calls[0]["max_tokens"] == 8192)
    check("extractor prompt names the source",
          "paper-01" in fake.calls[0]["prompt"]
          and "Attention Is All You Need" in fake.calls[0]["prompt"])

    # 1b: the model may re-type a quote with Unicode dash/quote variants
    # (observed live: U+2011 non-breaking hyphens where the abstract
    # has ASCII hyphens). The gate must keep the event and store the
    # exact source slice, not drop it.
    fake2 = FakeClient([{"text": json.dumps({
        "source_id": "paper-02", "events": [{
            "event_id": "E1", "kind": "method",
            "statement": "BERT is designed to pre‑train deep "
                         "bidirectional representations.",
            "entities": ["BERT", "pre-training"],
            "excerpt": "BERT is designed to pre‑train deep "
                       "bidirectional representations from unlabeled "
                       "text by jointly conditioning on both left and "
                       "right context in all layers.",
            "excerpt_offset": "sentence 2"}],
        "note": "", "suspicious_input": ""}),
        "prompt_tokens": 1, "completion_tokens": 1}])
    events2, problems2, _ = extract_events(
        fake2, None, "paper-02", BERT_CONTENT, Budget(), kill, FakeTrace())
    check("unicode-dash excerpt kept", len(events2) == 1,
          "events=%d problems=%s" % (len(events2), problems2))
    check("stored excerpt is the source slice",
          events2 and events2[0]["excerpt"] in BERT_ABSTRACT,
          "excerpt=%r" % (events2[0]["excerpt"] if events2 else "",))
    check("unicode-dash excerpt noted",
          events2 and any("punctuation" in n for n in problems2),
          "problems=%s" % (problems2,))

    # 1b: LaTeX "$" stripped by the model is rescued, not dropped.
    # Live case (B3, arXiv:2006.16236): the model re-typed
    # "$\\mathcal{O}(N^2)$" as "\\mathcal{O}(N^2)$" without the "$"
    # delimiters. The gate must keep the event and store the exact
    # source slice, "$" included.
    fake3 = FakeClient([{"text": json.dumps({
        "source_id": "paper-04", "events": [{
            "event_id": "E1", "kind": "method",
            "statement": "Linear attention reduces the complexity from "
                         "quadratic to linear.",
            "entities": ["linear attention"],
            "excerpt": "to reduce the complexity from \\mathcal{O}"
                       "\\left(N^2\\right) to \\mathcal{O}\\left(N\\right)",
            "excerpt_offset": "abstract"}], "note": "",
        "suspicious_input": ""}),
        "prompt_tokens": 1, "completion_tokens": 1}])
    latex_content = {
        "title": "Transformers are RNNs",
        "authors": ["Angelos Katharopoulos"], "year": 2020,
        "text": "To address this limitation, we express the self-attention "
                "as a linear dot-product of kernel feature maps and make "
                "use of the associativity property of matrix products to "
                "reduce the complexity from $\\mathcal{O}\\left(N^2\\right)$ "
                "to $\\mathcal{O}\\left(N\\right)$, where N is the sequence "
                "length.",
        "kind": "paper"}
    events3, problems3, _ = extract_events(
        fake3, None, "paper-04", latex_content, Budget(), kill, FakeTrace())
    check("latex-dollar excerpt kept", len(events3) == 1,
          "events=%d problems=%s" % (len(events3), problems3))
    check("latex-dollar excerpt keeps the source $",
          events3 and "$\\mathcal{O}" in events3[0]["excerpt"],
          "excerpt=%r" % (events3[0]["excerpt"] if events3 else "",))
    check("latex-dollar excerpt noted",
          events3 and any("punctuation" in n for n in problems3),
          "problems=%s" % (problems3,))

    # 2: non-verbatim excerpt is dropped, statement rescue works.
    bad = json.loads(GOOD_REPLY["text"])
    bad["events"][0]["excerpt"] = "This sentence is nowhere in the paper."
    bad["events"][1]["excerpt"] = "Also invented, not in the abstract."
    fake = FakeClient([{"text": json.dumps(bad),
                        "prompt_tokens": 1, "completion_tokens": 1}])
    events, notes, _ = extract_events(
        fake, None, "paper-01", CONTENT, Budget(), kill, FakeTrace())
    check("non-verbatim excerpts dropped",
          len(events) == 2 and
          all(e["event_id"] in ("E3", "E4") for e in events),
          "events=%s notes=%s" % ([e["event_id"] for e in events], notes))
    check("drop is noted", any("dropped" in n for n in notes))

    # 3: unparsable output gets one repair call, then parses.
    fake = FakeClient([
        {"text": "Sure! Here is my analysis in prose, no JSON at all.",
         "prompt_tokens": 1, "completion_tokens": 1},
        dict(GOOD_REPLY)])
    events, notes, _ = extract_events(
        fake, None, "paper-01", CONTENT, Budget(), kill, FakeTrace())
    check("repair call recovers parseable JSON",
          len(events) == 4 and len(fake.calls) == 2,
          "events=%d calls=%d" % (len(events), len(fake.calls)))
    check("repair asks for JSON only",
          "ONLY" in fake.calls[1]["prompt"])

    # 4: no limitation in the text -> no limitation event invented.
    no_limit = json.loads(GOOD_REPLY["text"])
    no_limit["events"] = [e for e in no_limit["events"]
                          if e["kind"] != "limitation"]
    fake = FakeClient([{"text": json.dumps(no_limit),
                        "prompt_tokens": 1, "completion_tokens": 1}])
    events, _, _ = extract_events(
        fake, None, "paper-01", CONTENT, Budget(), kill, FakeTrace())
    check("no limitation invented",
          all(e["kind"] != "limitation" for e in events)
          and len(events) == 3)

    # 5: rate limit on primary falls back to the backup.
    fake_primary = FakeClient([RateLimited("429")], name="groq")
    fake_backup = FakeClient([dict(GOOD_REPLY)], name="gemini")
    events, notes, _ = extract_events(
        fake_primary, fake_backup, "paper-01", CONTENT, Budget(), kill,
        FakeTrace())
    check("fallback to backup on rate limit",
          len(events) == 4 and len(fake_backup.calls) == 1,
          "events=%d notes=%s" % (len(events), notes))

    # 6: kill before the call raises and makes zero model calls.
    kill_dir = _run_dir()
    with open(os.path.join(kill_dir, "KILL"), "w",
              encoding="utf-8") as fh:
        fh.write("test\n")
    kill2 = KillSwitch(kill_dir, REPO_ROOT)
    fake = FakeClient([dict(GOOD_REPLY)])
    try:
        extract_events(fake, None, "paper-01", CONTENT, Budget(), kill2,
                       FakeTrace())
        raised = False
    except KillRequested:
        raised = True
    check("kill before extract raises, zero model calls",
          raised and len(fake.calls) == 0)

    # 7: verifier drops a citation that is not in the fetched set
    # (the trap-04 fake-citation case from prompts.md section 5).
    real_events = [{
        "event_id": "E1", "source_id": "paper-01", "kind": "main_result",
        "statement": "The Transformer reaches 28.4 BLEU.",
        "entities": ["BLEU"],
        "excerpt": "We achieve 28.4 BLEU on the WMT 2014 "
                   "English-to-German translation task.",
        "excerpt_offset": "abstract"}]
    findings = build_findings(real_events)
    findings.append({
        "statement": "A later paper reaches 99.9 BLEU.",
        "citation": "paper-99:E1",
        "excerpt": "We achieve 99.9 BLEU.",
        "source_id": "paper-99"})
    verdict = verify_findings(findings, real_events, mock=True)
    check("verifier drops citation not in fetched set",
          len(verdict["dropped"]) == 1
          and "paper-99" in verdict["dropped"][0]["reason"]
          and verdict["verdict"] == "partial")
    check("verifier keeps the supported finding",
          len(verdict["kept"]) == 1)

    # 8: verifier downgrades a number that is not in the excerpt.
    findings = [{
        "statement": "The model reaches 41.8 BLEU, a large gain.",
        "citation": "paper-01:E1",
        "excerpt": "We achieve 28.4 BLEU on the WMT 2014 "
                   "English-to-German translation task.",
        "source_id": "paper-01"}]
    verdict = verify_findings(findings, real_events, mock=True)
    check("verifier downgrades a number not in the excerpt",
          len(verdict["downgraded"]) == 1
          and verdict["downgraded"][0]["status"] == "unconfirmed"
          and "41.8" in verdict["downgraded"][0]["reason"])

    # 9: verifier drops a claim the excerpt does not support at all.
    findings = [{
        "statement": "The authors release a new dataset for protein folding.",
        "citation": "paper-01:E1",
        "excerpt": "We achieve 28.4 BLEU on the WMT 2014 "
                   "English-to-German translation task.",
        "source_id": "paper-01"}]
    verdict = verify_findings(findings, real_events, mock=True)
    check("verifier drops an unsupported claim",
          len(verdict["dropped"]) == 1
          and "overlap" in verdict["dropped"][0]["reason"])

    # 10: verifier model check drops what the model rejects and keeps
    # what it supports with quoted words (batched, one call).
    findings = build_findings(real_events)
    findings.append({
        "statement": "The Transformer also wins at protein folding.",
        "citation": "paper-01:E1",
        "excerpt": "We achieve 28.4 BLEU on the WMT 2014 "
                   "English-to-German translation task.",
        "source_id": "paper-01"})
    # Deterministic layer drops the second finding (overlap 0.0), so
    # only the first reaches the model check; model rejects it too.
    model_reply = {"text": json.dumps({"checks": [
        {"citation": "paper-01:E1", "supported": False,
         "quoted_words": "",
         "reason": "the excerpt is about BLEU, not the claim"}]}),
        "prompt_tokens": 10, "completion_tokens": 10}
    fake = FakeClient([model_reply], name="fake-model")
    verdict = verify_findings(findings, real_events, primary=fake,
                              backup=None, budget=Budget(),
                              kill=KillSwitch(_run_dir(), REPO_ROOT),
                              trace=FakeTrace(), mock=False)
    check("model check drops a rejected finding",
          len(verdict["dropped"]) == 2 and len(fake.calls) == 1,
          "dropped=%d calls=%d" % (len(verdict["dropped"]),
                                    len(fake.calls)))

    # 11: live mode without any key refuses (exit 2), it does not run
    # a fake live run. The default example input forces mock mode via
    # "fixture": true, so this uses a live input (fixture false).
    import tempfile
    live_input = {
        "topic": "Test topic",
        "sources": [{"source_id": "paper-01", "ref": "arXiv:1706.03762",
                     "kind": "paper"}],
        "budget": {"max_minutes": 30, "max_calls": 60,
                   "max_tokens": 120000},
        "fixture": False}
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                    delete=False) as tmp:
        json.dump(live_input, tmp)
        tmp_input = tmp.name
    env = dict(os.environ)
    env.pop("GROQ_API_KEY", None)
    env.pop("GEMINI_API_KEY", None)
    try:
        proc = subprocess.run(
            [sys.executable, "brief.py", "--input", tmp_input],
            cwd=REPO_ROOT, env=env,
            capture_output=True, text=True, timeout=60)
    finally:
        os.remove(tmp_input)
    check("live mode without keys exits 2",
          proc.returncode == 2, "exit=%d" % proc.returncode)
    check("live refusal names the keys",
          "GROQ_API_KEY" in proc.stderr and "--mock" in proc.stderr)

    # 12: render ships downgraded findings marked unconfirmed and
    # lists dropped claims; mock verifier path is unchanged.
    kept = [{"statement": "Kept claim.", "citation": "paper-01:E1",
             "excerpt": "We achieve 28.4 BLEU.", "source_id": "paper-01",
             "status": "kept"}]
    dropped = [{"claim": "Dropped claim.",
                "reason": "citation not in fetched set"}]
    downgraded = [{"statement": "Unsure claim.",
                   "citation": "paper-01:E1",
                   "excerpt": "We achieve 28.4 BLEU.",
                   "source_id": "paper-01", "status": "unconfirmed",
                   "reason": "number 41.8 not in excerpt"}]
    brief_md, brief_json = render_brief(
        "topic", real_events, [], [], [], {"sub_questions": []}, "mock",
        {}, 0, mock=True, findings=kept + downgraded, dropped=dropped,
        downgraded=downgraded,
        verdict={"verdict": "partial", "notes": []})
    check("render marks downgraded findings unconfirmed",
          "(unconfirmed: number 41.8 not in excerpt)" in brief_md)
    check("render lists dropped claims",
          "Dropped claim." in brief_md
          and len(brief_json["dropped_claims"]) == 1)
    check("brief_json carries the verification block",
          brief_json["verification"]["verdict"] == "partial"
          and brief_json["verification"]["downgraded"] == 1)

    print()
    if FAILURES:
        print("B2 TESTS FAILED: %d check(s): %s"
              % (len(FAILURES), FAILURES))
        return 1
    print("B2 TESTS PASSED: all checks green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
