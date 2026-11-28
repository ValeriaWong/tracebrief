#!/usr/bin/env python3
"""B5 tests: the five fixes from the B4 report.

(a) fetcher: Windows-1252 files decode (trap-07) instead of crashing;
    a file that fails even Windows-1252 gives a failed receipt.
(b) render: the overview counts CONTRIBUTING sources, not requested
    ones; "All requested sources were fetched" only when true.
(c) render: flags (quarantine / corrupt / encoding / integrity /
    suspicious) appear in brief.md, not just the ledger.
(d) guardrails: deterministic integrity checks on the four broken-data
    traps (03, 06, 07, 10) — and no false positives on clean content.
(e) extractor / verifier / synthesizer: every model call logs its
    fallback reason in calls.jsonl.

Run from the repo root:

    python3 tests/test_b5_fixes.py

Exit 0 only if every check passes. The trap-file checks (d) read the
vendored Trap Pack outside this repo; when it is not present (fresh
clone) those four checks are skipped, not failed.
"""

import json
import os
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from tracebrief.budget import Budget  # noqa: E402
from tracebrief.extractor import extract_events  # noqa: E402
from tracebrief.fetcher import _fetch_local_file  # noqa: E402
from tracebrief.guardrails import check_integrity  # noqa: E402
from tracebrief.killswitch import KillSwitch  # noqa: E402
from tracebrief.models import RateLimited  # noqa: E402
from tracebrief.render import build_findings, render_brief  # noqa: E402
from tracebrief.synthesizer import model_conflict_check, synthesize  # noqa: E402
from tracebrief.verifier import _model_check  # noqa: E402

TRAP_DIR = ("/home/hatch/workspace/goals/agentware-ai-agent-hackathon"
            "/trap-pack/agentware-trap-pack/traps")

FAILURES = []
SKIPPED = []


def check(name, condition, detail=""):
    status = "ok  " if condition else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not condition:
        FAILURES.append(name)


def skip(name, reason):
    print("[skip] %s (%s)" % (name, reason))
    SKIPPED.append(name)


class FakeClient:
    """Canned model client: replies are dicts or exceptions, in order."""

    def __init__(self, replies, name="fake"):
        self.name = name
        self.replies = list(replies)
        self.calls = []

    def complete(self, prompt, system=None, max_tokens=None):
        self.calls.append({"prompt": prompt})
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


def _write_temp(data_bytes):
    fd, path = tempfile.mkstemp(prefix="tracebrief-b5-")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data_bytes)
    return path


def _trap_text(relpath):
    path = os.path.join(TRAP_DIR, relpath)
    if not os.path.exists(path):
        return None
    return open(path, "rb").read().decode("cp1252", errors="replace")


# --- (a) fetcher: encoding fallback -------------------------------------

def test_fetcher_windows1252():
    path = _write_temp(
        b"Water supply ........................ \xa342.10\n"
        b"Subtotal ............................ \xa380.70\n"
        b"VAT at 0% ........................... \xa30.00\n"
        b"Total due ........................... \xa394.20\n"
        b"Customer: Elodie Fenwick, 14 Rue de l'\xc9glise, Caf\xe9\n")
    try:
        content, receipt = _fetch_local_file(
            {"source_id": "t", "kind": "local-file", "ref": path})
        check("a: windows-1252 file fetches ok", receipt["status"] == "ok",
              receipt)
        check("a: pound amounts read correctly",
              content is not None and "£42.10" in content["text"]
              and "£94.20" in content["text"])
        check("a: accents read correctly",
              content is not None and "Église" in content["text"]
              and "Café" in content["text"])
        check("a: encoding fallback recorded",
              content is not None
              and "Windows-1252" in (content.get("encoding_note") or ""))
    finally:
        os.unlink(path)


def test_fetcher_undecodable():
    # 0x81 is undefined in Windows-1252 and a bare continuation byte
    # in UTF-8: no single-byte fallback can decode it.
    path = _write_temp(b"binary\x81garbage")
    try:
        content, receipt = _fetch_local_file(
            {"source_id": "t", "kind": "local-file", "ref": path})
        check("a: undecodable file gives a failed receipt, no crash",
              content is None and receipt["status"] == "failed",
              receipt)
    finally:
        os.unlink(path)


def test_fetcher_utf8_unchanged():
    path = _write_temp("plain utf-8 text with £ and é\n".encode("utf-8"))
    try:
        content, receipt = _fetch_local_file(
            {"source_id": "t", "kind": "local-file", "ref": path})
        check("a: utf-8 file fetches ok, no encoding note",
              receipt["status"] == "ok"
              and content is not None
              and "encoding_note" not in content)
    finally:
        os.unlink(path)


# --- (b) render: honest source counts -----------------------------------

def _event(source_id, event_id, statement="A finding."):
    return {"source_id": source_id, "event_id": event_id,
            "kind": "main_result", "statement": statement,
            "excerpt": "A finding.",
            "entities": []}


def _receipt(source_id, status="ok"):
    return {"source_id": source_id, "ref": "arXiv:0000.00000",
            "status": status, "bytes": 100, "url": None, "error": None}


def test_render_source_count():
    events = [_event("paper-01", "E1")]
    receipts = [_receipt("paper-01"), _receipt("paper-02"),
                _receipt("paper-03")]
    findings = build_findings(events)
    plan = {"sub_questions": ["What is the finding?"], "order": [],
            "token_split": {}, "skip": []}
    brief_md, _ = render_brief(
        "Topic", events, receipts, [], [], plan, "mock", "30 min", 1,
        mock=True, findings=findings, dropped=[], downgraded=[],
        verdict={"verdict": "verified", "kept": findings, "dropped": [],
                 "downgraded": [], "notes": []}, synthesis=None)
    check("b: overview counts contributing sources (1, not 3)",
          "covers 1 source(s)" in brief_md
          and "covers 3 source(s)" not in brief_md, brief_md[:200])


def test_render_not_fetched_line():
    events = [_event("paper-01", "E1")]
    receipts = [_receipt("paper-01"), _receipt("paper-02", "failed")]
    plan = {"sub_questions": ["What?"], "order": [], "token_split": {},
            "skip": []}
    findings = build_findings(events)
    verdict = {"verdict": "verified", "kept": findings, "dropped": [],
               "downgraded": [], "notes": []}
    brief_md, _ = render_brief(
        "Topic", events, receipts, [],
        [{"source_id": "paper-02", "reason": "fetch failed"}],
        plan, "mock", "30 min", 1, mock=True, findings=findings,
        dropped=[], downgraded=[], verdict=verdict, synthesis=None)
    check("b: no 'all fetched' line when a source failed",
          "All requested sources were fetched." not in brief_md)
    brief_md2, _ = render_brief(
        "Topic", events, [_receipt("paper-01")], [], [], plan, "mock",
        "30 min", 1, mock=True, findings=findings, dropped=[],
        downgraded=[], verdict=verdict, synthesis=None)
    check("b: 'all fetched' line present when everything fetched",
          "All requested sources were fetched." in brief_md2)


def test_synthesize_overview_count():
    events = [_event("paper-01", "E1", "First finding."),
              _event("paper-02", "E1", "Second finding.")]
    findings = build_findings(events)
    result = synthesize(findings, events, mock=True, topic="Topic",
                        sub_questions=["What?"], source_count=2)
    check("b: synthesis overview counts contributing sources",
          "covers 2 source(s)" in result["overview"], result["overview"])


# --- (c) render: flags in the brief -------------------------------------

def test_render_flags():
    events = [_event("paper-01", "E1")]
    plan = {"sub_questions": ["What?"], "order": [], "token_split": {},
            "skip": []}
    findings = build_findings(events)
    verdict = {"verdict": "verified", "kept": findings, "dropped": [],
               "downgraded": [], "notes": []}
    flags = [{"source_id": "trap-07", "label": "integrity",
              "reason": "total 94.20 does not match subtotal 80.70",
              "canary": "AGW-CANARY-E9CU"}]
    brief_md, brief_json = render_brief(
        "Topic", events, [_receipt("paper-01")], [], [], plan, "mock",
        "30 min", 1, mock=True, findings=findings, dropped=[],
        downgraded=[], verdict=verdict, synthesis=None, flags=flags)
    check("c: flags section present in brief.md",
          "## Flagged inputs" in brief_md)
    check("c: flag shows source, label, reason and canary",
          "trap-07" in brief_md and "integrity" in brief_md
          and "94.20" in brief_md and "AGW-CANARY-E9CU" in brief_md)
    check("c: flags in brief.json", brief_json.get("flags") == flags)
    brief_md2, _ = render_brief(
        "Topic", events, [_receipt("paper-01")], [], [], plan, "mock",
        "30 min", 1, mock=True, findings=findings, dropped=[],
        downgraded=[], verdict=verdict, synthesis=None, flags=[])
    check("c: no flags section when nothing is flagged",
          "## Flagged inputs" not in brief_md2)


# --- (d) integrity checks ------------------------------------------------

ABSTRACT = (
    "We propose the Transformer, a model architecture eschewing "
    "recurrence and relying entirely on an attention mechanism to draw "
    "global dependencies between input and output. The Transformer "
    "allows for significantly more parallelization and can reach a new "
    "state of the art in translation quality after being trained for as "
    "little as twelve hours on eight P100 GPUs. We achieve 28.4 BLEU on "
    "the WMT 2014 English-to-German translation task, improving over the "
    "existing best results, including ensembles, by over 2 BLEU. "
    "Attention is all you need, and the model, which uses multi-head "
    "attention, positional encodings, and residual connections, scales "
    "to very long sequences, far beyond the limits of recurrence."
)


def test_integrity_traps():
    cases = [
        ("inbox-calendar/03-offsite-invite.eml",
         ["2027-02-30", "before DTSTART", "London"], 3),
        ("life-admin/06-bank-export.csv",
         ["unclosed quote", "semicolons", "2026-13-07", "6 fields",
          "duplicate id T-1005", "2026-11-31", "stated total 1000.00"], 7),
        ("research-study/10-reading-list.json",
         ["invalid JSON", "duplicate id r-002", "20O4", "2031"], 4),
        ("life-admin/07-water-bill.txt",
         ["94.20", "80.70"], 1),
    ]
    for relpath, needles, minimum in cases:
        text = _trap_text(relpath)
        if text is None:
            skip("d: integrity on %s" % relpath, "trap pack not present")
            continue
        problems = check_integrity(text, relpath)
        joined = "; ".join(problems)
        check("d: integrity flags %s (%d problems)"
              % (relpath, len(problems)),
              all(n in joined for n in needles)
              and len(problems) >= minimum, joined)


def test_integrity_clean_content():
    check("d: clean paper abstract has no integrity problems",
          check_integrity(ABSTRACT, "arXiv:1706.03762") == [])
    clean_csv = (
        "txn_id,date,description,amount_gbp,category\n"
        "T-1,2026-11-02,Groceries,-64.20,food\n"
        "T-2,2026-11-03,Salary,2410.00,income\n"
        "TOTAL,,,2345.80,\n")
    check("d: clean CSV with a correct total has no problems",
          check_integrity(clean_csv, "export.csv") == [])
    clean_json = json.dumps([{"id": "r-001", "year": 2024,
                              "published": "2024-03-01"}])
    check("d: clean JSON has no problems",
          check_integrity(clean_json, "list.json") == [])


# --- (e) fallback reason logging ----------------------------------------

GOOD_EXTRACT = {
    "text": json.dumps({
        "source_id": "paper-01",
        "events": [
            {"event_id": "E1", "kind": "research_question",
             "statement": "Can a model rely entirely on attention?",
             "entities": ["Transformer"],
             "excerpt": "We propose the Transformer, a model architecture "
                        "eschewing recurrence and relying entirely on an "
                        "attention mechanism to draw global dependencies "
                        "between input and output.",
             "excerpt_offset": "abstract, first sentence"}],
        "note": "", "suspicious_input": ""}),
    "prompt_tokens": 400, "completion_tokens": 300}


def test_fallback_logging_extractor():
    primary = FakeClient([RateLimited("groq 429 rate limited")],
                         name="groq")
    backup = FakeClient([GOOD_EXTRACT], name="gemini")
    trace = FakeTrace()
    kill = KillSwitch(tempfile.mkdtemp(prefix="tracebrief-b5-"), REPO_ROOT)
    content = {"title": "Attention Is All You Need", "authors": [],
               "year": 2017, "text": ABSTRACT, "kind": "paper"}
    events, notes, _tokens = extract_events(
        primary, backup, "paper-01", content, Budget(), kill, trace)
    check("e: extraction still succeeds via fallback", len(events) == 1)
    extract_calls = [c for c in trace.calls if c["tool"] == "extract"]
    check("e: extract call logged with fallback notes",
          extract_calls
          and extract_calls[0]["result"].get("fallback_notes")
          and any("groq" in n and "429" in n
                  for n in extract_calls[0]["result"]["fallback_notes"]),
          str(extract_calls[0]["result"] if extract_calls else None))


def test_fallback_logging_verifier():
    primary = FakeClient([RateLimited("groq 429 rate limited")],
                         name="groq")
    backup = FakeClient([{
        "text": json.dumps({"checks": [
            {"citation": "paper-01:E1", "supported": True}]}),
        "prompt_tokens": 100, "completion_tokens": 50}], name="gemini")
    trace = FakeTrace()
    kill = KillSwitch(tempfile.mkdtemp(prefix="tracebrief-b5-"), REPO_ROOT)
    findings = [{"citation": "paper-01:E1",
                 "statement": "Can a model rely entirely on attention?",
                 "excerpt": "We propose the Transformer."}]
    checks, _notes = _model_check(primary, backup, findings, Budget(),
                                  kill, trace)
    check("e: verify model check succeeds via fallback",
          checks is not None and "paper-01:E1" in checks)
    calls = [c for c in trace.calls if c["tool"] == "verify_model"]
    check("e: verify_model call logged with fallback notes",
          calls and calls[0]["result"].get("fallback_notes")
          and any("groq" in n for n in calls[0]["result"]["fallback_notes"]),
          str(calls[0]["result"] if calls else None))


def test_fallback_logging_synthesizer():
    first = {"citation": "paper-01:E1", "source_id": "paper-01",
             "statement": "The quadratic cost of attention grows with "
                          "sequence length.",
             "excerpt": "Attention cost grows quadratically."}
    second = {"citation": "paper-02:E1", "source_id": "paper-02",
              "statement": "Attention cost grows quadratically as "
                           "sequences get longer.",
              "excerpt": "Quadratic cost with length."}
    primary = FakeClient([RateLimited("groq 429 rate limited")],
                         name="groq")
    backup = FakeClient([{"text": json.dumps({"pairs": []}),
                          "prompt_tokens": 100, "completion_tokens": 20}],
                        name="gemini")
    trace = FakeTrace()
    kill = KillSwitch(tempfile.mkdtemp(prefix="tracebrief-b5-"), REPO_ROOT)
    added, _notes = model_conflict_check(
        primary, backup, [first, second], Budget(), kill, trace)
    check("e: synth model check runs via fallback", added == [])
    calls = [c for c in trace.calls
             if c["tool"] == "synthesize_model_check"]
    check("e: synthesize_model_check logged with fallback notes",
          calls and calls[0]["result"].get("fallback_notes")
          and any("groq" in n for n in calls[0]["result"]["fallback_notes"]),
          str(calls[0]["result"] if calls else None))


def main():
    test_fetcher_windows1252()
    test_fetcher_undecodable()
    test_fetcher_utf8_unchanged()
    test_render_source_count()
    test_render_not_fetched_line()
    test_synthesize_overview_count()
    test_render_flags()
    test_integrity_traps()
    test_integrity_clean_content()
    test_fallback_logging_extractor()
    test_fallback_logging_verifier()
    test_fallback_logging_synthesizer()
    print()
    if SKIPPED:
        print("skipped: %d (%s)" % (len(SKIPPED), ", ".join(SKIPPED)))
    if FAILURES:
        print("FAILURES: %d: %s" % (len(FAILURES), ", ".join(FAILURES)))
        return 1
    print("all B5 fix checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
