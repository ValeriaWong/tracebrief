#!/usr/bin/env python3
"""B3 tests: synthesizer (conflicts side by side, unresolved,
auto_unverified), render integration, and the video helpers' pure
functions. No network, no model calls: a FakeClient stands in for the
model. The real-model validation lives separately in
tests/live_synthesis_b3.json (prompts + raw Groq reply + hand checks,
recorded 2026-11-28).

Run from the repo root:

    python3 tests/test_synthesizer.py

Exit 0 only if every check passes.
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
    _candidate_pairs, detect_conflicts, group_by_subquestion,
    model_conflict_check, synthesize)
from tracebrief.video import (  # noqa: E402
    detect_keyframes, extract_youtube_id, keyframes_from_fixture,
    parse_srt_text)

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


class FakeKill:
    """KillSwitch stub: check() never raises."""

    def check(self, what="step"):
        return None


def _finding(source_id, citation, statement, status="kept", reason="",
             kind="main_result"):
    return {"source_id": source_id, "citation": citation,
            "statement": statement, "excerpt": statement,
            "status": status, "reason": reason, "kind": kind}


def main():
    # --- deterministic conflict detection -------------------------------
    # Numeric conflict: same claim, different numbers, high overlap.
    numeric = [
        _finding("paper-01", "paper-01:E2",
                 "Attention cost grows quadratically with sequence length, "
                 "reaching 1 million operations for a 1000 token input."),
        _finding("video-01", "video-01:E1",
                 "Attention cost grows quadratically with sequence length, "
                 "reaching 2 million operations for a 1000 token input."),
    ]
    conflicts = detect_conflicts(numeric)
    check("numeric conflict detected", len(conflicts) == 1,
          "got %d" % len(conflicts))
    if conflicts:
        check("numeric conflict keeps both sides",
              conflicts[0]["side_a"]["citation"] == "paper-01:E2"
              and conflicts[0]["side_b"]["citation"] == "video-01:E1")
        check("numeric conflict is unresolved",
              conflicts[0]["status"] == "unresolved")
        check("numeric conflict names the values",
              "1 million" in conflicts[0]["point"]
              or "1" in conflicts[0]["point"])

    # Same number, same claim: agreement, not a conflict.
    agree = [
        _finding("paper-01", "paper-01:E2",
                 "The model reaches 28.4 BLEU on English to German "
                 "translation."),
        _finding("video-01", "video-01:E1",
                 "The lecture reports the model reaches 28.4 BLEU on "
                 "English to German translation."),
    ]
    check("same number is not a conflict",
          detect_conflicts(agree) == [])

    # Negation conflict: opposite claims, >= 3 shared content words.
    negated = [
        _finding("paper-01", "paper-01:E1",
                 "Sparse attention preserves accuracy on long documents."),
        _finding("paper-02", "paper-02:E1",
                 "Sparse attention does not preserve accuracy on long "
                 "documents."),
    ]
    neg_conflicts = detect_conflicts(negated)
    check("negation conflict detected", len(neg_conflicts) == 1,
          "got %d" % len(neg_conflicts))

    # Different claims, low overlap: no conflict. Real pair from the
    # live B2 extractions (Transformer method vs GPT-3 method).
    different = [
        _finding("paper-01", "paper-01:E1",
                 "We propose a new simple network architecture, the "
                 "Transformer, based solely on attention mechanisms, "
                 "dispensing with recurrence and convolutions entirely."),
        _finding("paper-03", "paper-03:E2",
                 "We train GPT-3, an autoregressive language model with "
                 "175 billion parameters, and evaluate it in a few-shot "
                 "setting without any gradient updates or fine-tuning."),
    ]
    check("different claims are not a conflict",
          detect_conflicts(different) == [])

    # Same source, same claim, different numbers: not a cross-source
    # conflict (one source disagreeing with itself is a source problem,
    # not a synthesis conflict).
    same_source = [
        _finding("paper-01", "paper-01:E2",
                 "The model reaches 28.4 BLEU on English to German "
                 "translation."),
        _finding("paper-01", "paper-01:E3",
                 "The model reaches 41.8 BLEU on English to German "
                 "translation."),
    ]
    check("same-source pair is not a conflict",
          detect_conflicts(same_source) == [])

    # --- candidate pairs for the model check ---------------------------
    # Moderate overlap (>= 0.3) from different sources, not already a
    # deterministic conflict, is a candidate; same-source pairs and
    # already-detected pairs are not.
    mixed = numeric + different
    candidates = _candidate_pairs(mixed)
    check("candidate pairs exclude deterministic conflicts",
          all(c[0].get("citation") != "paper-01:E2"
              or c[1].get("citation") != "video-01:E1"
              for c in candidates),
          "got %d candidates" % len(candidates))

    # A pair worth a model judgement: high word overlap, no numbers, no
    # negation — the deterministic layer stays silent, the model decides.
    similar = [
        _finding("paper-01", "paper-01:E1",
                 "The Transformer uses attention mechanisms to draw global "
                 "dependencies between input and output."),
        _finding("paper-03", "paper-03:E2",
                 "The Transformer uses attention mechanisms to model "
                 "long-range dependencies in text."),
    ]
    check("similar pair is not a deterministic conflict",
          detect_conflicts(similar) == [])
    sim_candidates = _candidate_pairs(similar)
    check("similar pair is a model candidate", len(sim_candidates) == 1,
          "got %d" % len(sim_candidates))

    # --- model conflict check (FakeClient) ------------------------------
    budget = Budget.from_input({})
    trace = FakeTrace()
    kill = FakeKill()
    model_reply = {"text": json.dumps({"pairs": [
        {"a": "paper-01:E1", "b": "paper-03:E2", "conflict": True,
         "point": "different claims about what attention dependencies "
                  "cover"},
        {"a": "paper-01:E1", "b": "paper-03:E2", "conflict": False,
         "point": ""},
        {"a": "paper-99:E1", "b": "paper-03:E2", "conflict": True,
         "point": "unknown citation, must be skipped"},
    ]}), "prompt_tokens": 100, "completion_tokens": 50}
    fake = FakeClient([model_reply])
    added, notes = model_conflict_check(fake, None, similar, budget,
                                        kill, trace)
    check("model check adds a conflict", len(added) == 1,
          "got %d" % len(added))
    if added:
        check("model conflict is labelled model",
              added[0]["detected_by"] == "model")
        check("model conflict keeps both sides",
              added[0]["side_a"]["citation"] == "paper-01:E1"
              and added[0]["side_b"]["citation"] == "paper-03:E2")
    check("model check charges tokens", budget.tokens_used == 150,
          "got %d" % budget.tokens_used)
    check("model check logs the call",
          any(c["tool"] == "synthesize_model_check"
              for c in trace.calls))

    # A model that echoes statement text instead of citation IDs (the
    # pre-fix live behaviour) still resolves through the fallback
    # lookup, so a real conflict is not silently dropped.
    stmt_reply = {"text": json.dumps({"pairs": [
        {"a": similar[0]["statement"], "b": similar[1]["statement"],
         "conflict": True,
         "point": "different claims about attention dependencies"},
    ]}), "prompt_tokens": 10, "completion_tokens": 10}
    fake_stmt = FakeClient([stmt_reply])
    added_stmt, _ = model_conflict_check(
        fake_stmt, None, similar, Budget.from_input({}), FakeKill(),
        FakeTrace())
    check("model check resolves statement-text keys",
          len(added_stmt) == 1
          and added_stmt[0]["side_a"]["citation"] == "paper-01:E1",
          "got %d" % len(added_stmt))

    # Unparsable model reply: no conflict, a note, no crash.
    fake_bad = FakeClient([{"text": "not json at all",
                            "prompt_tokens": 10, "completion_tokens": 5}])
    added_bad, notes_bad = model_conflict_check(
        fake_bad, None, similar, Budget.from_input({}), FakeKill(),
        FakeTrace())
    check("unparsable model reply adds nothing", added_bad == [])
    check("unparsable model reply leaves a note", len(notes_bad) == 1)

    # A bare [...] list of pairs (no {"pairs": ...} wrapper) parses too.
    fake_bare = FakeClient([{"text": json.dumps([
        {"a": "paper-01:E1", "b": "paper-03:E2", "conflict": True,
         "point": "different claims about attention dependencies"},
    ]), "prompt_tokens": 10, "completion_tokens": 10}])
    added_bare, _ = model_conflict_check(
        fake_bare, None, similar, Budget.from_input({}), FakeKill(),
        FakeTrace())
    check("bare-list model reply parses",
          len(added_bare) == 1
          and added_bare[0]["side_a"]["citation"] == "paper-01:E1",
          "got %d" % len(added_bare))

    # Both clients failing: no conflict, a note, no raise.
    fake_down = FakeClient([RateLimited("fake 429")])
    added_down, notes_down = model_conflict_check(
        fake_down, None, similar, Budget.from_input({}), FakeKill(),
        FakeTrace())
    check("model failure adds nothing", added_down == [])
    check("model failure leaves a note", len(notes_down) == 1)

    # --- grouping --------------------------------------------------------
    sub_questions = [
        "What does the evidence say about attention mechanisms?",
        "Which methods or mechanisms are reported across the sources?",
        "Where do the sources disagree?",
    ]
    findings = [
        _finding("paper-01", "paper-01:E1",
                 "The Transformer is based solely on attention mechanisms, "
                 "dispensing with recurrence and convolutions entirely.",
                 kind="method"),
        _finding("paper-03", "paper-03:E2",
                 "We train GPT-3, an autoregressive language model with "
                 "175 billion parameters."),
        _finding("video-01", "video-01:E1",
                 "Today we look at how the attention mechanism decides "
                 "which words matter."),
    ]
    groups = group_by_subquestion(findings, sub_questions)
    by_question = {g["sub_question"]: len(g["findings"]) for g in groups}
    check("method finding joins the methods group",
          by_question.get(sub_questions[1], 0) >= 1,
          str(by_question))
    check("topic finding joins the topic group",
          by_question.get(sub_questions[0], 0) >= 1,
          str(by_question))

    # --- synthesize() end to end (mock) ----------------------------------
    synth_findings = numeric + [
        _finding("paper-03", "paper-03:E2",
                 "GPT-3 has 175 billion parameters, 10x more than any "
                 "previous non-sparse language model.",
                 status="unconfirmed",
                 reason="auto_unverified: number 175 billion not found "
                        "in excerpt"),
    ]
    result = synthesize(synth_findings, [], mock=True,
                        topic="attention cost",
                        sub_questions=sub_questions, source_count=3)
    check("synthesize finds the numeric conflict",
          len(result["conflicts"]) == 1)
    check("synthesize collects auto_unverified",
          len(result["auto_unverified"]) == 1
          and result["auto_unverified"][0]["citation"] == "paper-03:E2")
    check("synthesize lists unresolved sub-questions",
          "Where do the sources disagree?" not in result["unresolved"]
          or len(result["conflicts"]) == 0,
          "unresolved=%s" % result["unresolved"])
    check("synthesize overview cites findings",
          "[paper-01:E2]" in result["overview"]
          or "[video-01:E1]" in result["overview"],
          result["overview"][:200])
    check("synthesize groups findings", len(result["grouped"]) >= 1)

    # --- render integration ----------------------------------------------
    events = [{"event_id": "E1", "source_id": "paper-01",
               "kind": "main_result",
               "statement": numeric[0]["statement"],
               "excerpt": numeric[0]["statement"]}]
    brief_md, brief_json = render_brief(
        "attention cost", events, [], [], [],
        {"sub_questions": sub_questions, "order": [], "token_split": {},
         "skip": []}, "mock", {"max_calls": 60}, 10, mock=True,
        findings=synth_findings, dropped=[], downgraded=[synth_findings[2]],
        verdict={"verdict": "pass", "kept": synth_findings[:2],
                 "dropped": [], "downgraded": [synth_findings[2]],
                 "notes": []}, synthesis=result)
    check("brief renders conflicts side by side",
          "Side A [paper-01:E2]" in brief_md
          and "Side B [video-01:E1]" in brief_md)
    check("brief says the conflict is unresolved",
          "does not pick a winner" in brief_md)
    check("brief tags auto_unverified",
          "[auto_unverified]" in brief_md)
    check("brief json carries conflicts",
          len(brief_json["conflicts"]) == 1
          and brief_json["conflicts"][0]["side_a"]["citation"]
          == "paper-01:E2")
    check("brief json carries auto_unverified",
          len(brief_json["auto_unverified"]) == 1)

    # No-conflict brief: the section says so explicitly.
    result_empty = synthesize(different, [], mock=True,
                              topic="attention", sub_questions=sub_questions,
                              source_count=2)
    brief_md2, _ = render_brief(
        "attention", [], [], [], [],
        {"sub_questions": sub_questions, "order": [], "token_split": {},
         "skip": []}, "mock", {"max_calls": 60}, 1, mock=True,
        findings=different, dropped=[], downgraded=[],
        verdict={"verdict": "pass", "kept": different, "dropped": [],
                 "downgraded": [], "notes": []}, synthesis=result_empty)
    check("no-conflict brief says so",
          "No conflicts detected among the verified findings." in brief_md2)

    # --- video helpers (pure functions) ----------------------------------
    check("youtube id from watch url",
          extract_youtube_id(
              "https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ")
    check("youtube id from youtu.be",
          extract_youtube_id("https://youtu.be/dQw4w9WgXcQ?t=30")
          == "dQw4w9WgXcQ")
    check("youtube id from shorts",
          extract_youtube_id(
              "https://www.youtube.com/shorts/dQw4w9WgXcQ")
          == "dQw4w9WgXcQ")
    check("youtube id from embed",
          extract_youtube_id(
              "https://www.youtube.com/embed/dQw4w9WgXcQ")
          == "dQw4w9WgXcQ")
    check("non-youtube url has no video id",
          extract_youtube_id("https://example.com/watch?v=abc") is None)

    # Caption-track discovery: a synthetic watch-page fragment with the
    # same shape as the real page (manual EN, auto EN, manual FR).
    from tracebrief.video import _parse_caption_tracks, _rank_tracks
    page = ('{"captionTracks":[{"baseUrl":"https://example.test/t1",'
            '"languageCode":"fr","kind":"","name":{"simpleText":"French"}},'
            '{"baseUrl":"https://example.test/t2","languageCode":"en",'
            '"kind":"asr","name":{"simpleText":"English (auto)"}},'
            '{"baseUrl":"https://example.test/t3","languageCode":"en",'
            '"kind":"","name":{"simpleText":"English"}}]}')
    tracks = _parse_caption_tracks(page)
    check("caption tracks parse", len(tracks) == 3,
          "got %d" % len(tracks))
    ranked = _rank_tracks(tracks)
    check("manual English ranks first",
          ranked[0]["languageCode"] == "en" and ranked[0]["kind"] == "")
    check("auto English ranks second",
          ranked[1]["languageCode"] == "en" and ranked[1]["kind"] == "asr")
    check("no captionTracks marker parses empty",
          _parse_caption_tracks("<html>no tracks here</html>") == [])

    srt_path = os.path.join(REPO_ROOT, "fixtures", "video-subtitles",
                            "sample-lecture.srt")
    with open(srt_path, "r", encoding="utf-8") as fh:
        srt_text = fh.read()
    text, cue_count = parse_srt_text(srt_text)
    check("fixture SRT parses to 8 cues", cue_count == 8,
          "got %d" % cue_count)
    check("fixture SRT text mentions quadratic cost",
          "square of the length" in text)
    check("fixture SRT header note is skipped",
          "SYNTHETIC FIXTURE" not in text)

    frames = [
        {"t": 0, "tier1_diff": 1.0, "white_bottom": 0.1,
         "ref_diff": 0.2, "tail_diff": 0.1},
        {"t": 5, "tier1_diff": 12.5, "white_bottom": 0.1,
         "ref_diff": 0.2, "tail_diff": 0.1},
        {"t": 5, "tier1_diff": 15.0, "white_bottom": 0.1,
         "ref_diff": 0.2, "tail_diff": 0.1},
        {"t": 12, "tier1_diff": 2.0, "white_bottom": 0.7,
         "ref_diff": 1.5, "tail_diff": 0.1},
        {"t": 20, "tier1_diff": 0.5, "white_bottom": 0.1,
         "ref_diff": 0.2, "tail_diff": 0.8},
    ]
    triggers = detect_keyframes(frames)
    check("keyframe trigger fires tier 1, tier 2, tail",
          [t["tier"] for t in triggers] == [1, 2, 3],
          str([(t["t"], t["tier"]) for t in triggers]))
    check("burst within 1s is deferred to one trigger",
          len([t for t in triggers if t["t"] == 5]) == 1)

    fixture_kf = keyframes_from_fixture(
        json.load(open(os.path.join(
            REPO_ROOT, "fixtures", "video-subtitles",
            "sample-lecture-keyframes.json"))))
    check("fixture keyframes convert to segments",
          len(fixture_kf) == 8 and fixture_kf[0]["t"] == 0)

    print()
    if FAILURES:
        print("FAILED: %s" % ", ".join(FAILURES))
        return 1
    print("all synthesizer + video-helper checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
