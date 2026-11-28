"""Synthesizer (B3; plan.md section 3, prompts.md section 4).

Merges verified findings into the briefing structure. Rules enforced
here, in code (prompts.md section 4):

- Conflicts go side by side, never reconciled. Two findings that say
  opposite things are both kept and the conflict is listed with both
  sides and their citations; the brief never picks a winner.
- Numbers the model cannot verify are tagged auto_unverified (the
  verifier already downgrades such findings; the synthesizer collects
  them so the brief shows the tag).
- Anything unresolvable stays marked unresolved. A sub-question with
  no supporting finding gets "no evidence in the fetched sources",
  never an invented answer.
- Every finding sentence in the overview carries at least one citation.

Ordering note: the CLI verifies draft findings FIRST and synthesizes
the verified set (kept + downgraded). Conflicts are therefore computed
only over claims that survived verification; a claim that fails
verification never reaches the synthesizer.

Conflict detection is deterministic first (same claim, different
numbers; negation opposition), and in live mode a batched model call
checks the remaining candidate pairs. The model can only ADD
conflicts, never remove a deterministic one: a numeric mismatch is a
conflict whatever the model says, and a model disagreement is noted
in the conflict record.
"""

import json
import re

from tracebrief.extractor import _extract_json_object
from tracebrief.models import RateLimited, complete_with_fallback
from tracebrief.verifier import _STOPWORDS, _numbers, _words

SYNTH_MAX_TOKENS = 4096

_NEGATION = {
    "not", "no", "never", "fails", "failed", "cannot", "unable",
    "without", "lacks", "missing",
}

SYNTH_SYSTEM = (
    "You judge whether two research findings conflict. You are given "
    "pairs of findings, each with a citation and an excerpt. Say only "
    "whether each pair actually disagrees about the same thing. A pair "
    "that merely talks about different things does not conflict. Quote "
    "the words that disagree when you say conflict."
)

SYNTH_PROMPT = """Judge each pair below. For each, say whether the two findings actually disagree about the same thing, and quote the words that disagree (or write "" if they do not disagree).

Output JSON only, no other text. "a" and "b" are the citation IDs in
square brackets (for example "paper-01:E2"), NOT the finding text:
{"pairs": [{"a": "paper-01:E2", "b": "paper-02:E1", "conflict": true, "point": "..."}]}

Pairs:
%s
"""


def _swords(text):
    """Content words with light stemming, for the synthesizer only.
    Hyphenated tokens split ("self-attention" -> "self", "attention")
    and a trailing "s" is stripped for words longer than 3 chars
    ("mechanisms" -> "mechanism", "models" -> "model"), so a finding
    about "mechanisms" matches a sub-question about "mechanism" and
    vice versa. The verifier's _words is left untouched: this is
    matching vocabulary, not verification."""
    words = []
    for word in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if word in _STOPWORDS or len(word) <= 1:
            continue
        if len(word) > 3 and word.endswith("s") \
                and not word.endswith("ss"):
            word = word[:-1]
        words.append(word)
    return words


def _overlap(a, b):
    """Content-word overlap between two statements: |A cap B| /
    max(|A|, |B|). 0.0 when either side has no content words."""
    wa, wb = set(_swords(a)), set(_swords(b))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / max(len(wa), len(wb))


def _has_negation(statement):
    words = set(_words(statement))
    lowered = (statement or "").lower()
    if words & _NEGATION:
        return True
    return "does not" in lowered or "do not" in lowered


def detect_conflicts(findings):
    """Deterministic conflict detection over verified findings.

    Returns a list of conflict dicts:
    {"point", "side_a": finding, "side_b": finding,
     "detected_by": "deterministic", "evidence": str}.
    A pair is a conflict when:
    - the statements overlap heavily (>= 0.5) but the numbers differ
      (same claim, different values), or
    - the statements share >= 3 content words and exactly one side
      carries a negation (opposite claims about the same thing).
    """
    conflicts = []
    seen = set()
    for i, first in enumerate(findings):
        for second in findings[i + 1:]:
            if first.get("source_id") == second.get("source_id"):
                continue
            key = (first.get("citation"), second.get("citation"))
            if key in seen:
                continue
            a = first.get("statement") or ""
            b = second.get("statement") or ""
            overlap = _overlap(a, b)
            nums_a = _numbers(a)
            nums_b = _numbers(b)
            point = None
            evidence = ""
            if overlap >= 0.5 and nums_a and nums_b and nums_a != nums_b:
                point = ("different values for the same claim: %s vs %s"
                         % (", ".join(sorted(nums_a)),
                            ", ".join(sorted(nums_b))))
                evidence = ("content-word overlap %.2f; numbers %s vs %s"
                            % (overlap, sorted(nums_a), sorted(nums_b)))
            elif (len(set(_swords(a)) & set(_swords(b))) >= 3
                    and _has_negation(a) != _has_negation(b)
                    and overlap >= 0.3):
                point = "opposite claims about the same thing"
                evidence = ("shared content words: %s; negation on one "
                            "side only"
                            % ", ".join(sorted(set(_swords(a))
                                              & set(_swords(b)))[:6]))
            if point is None:
                continue
            seen.add(key)
            conflicts.append({
                "point": point,
                "side_a": first,
                "side_b": second,
                "status": "unresolved",
                "detected_by": "deterministic",
                "evidence": evidence,
            })
    return conflicts


def _candidate_pairs(findings):
    """Pairs worth a model judgement: moderate overlap (>= 0.15) from
    different sources, not already a deterministic conflict. The 0.15
    floor is calibrated on real data (B3 live validation, 21 findings
    from 5 sources): the most similar cross-source pair scores 0.22,
    so the original 0.3 floor made the model layer dead code — it
    never fired. 0.15 admits the top similar pairs for judgement while
    excluding the long tail (the quadratic-vs-linear paraphrase pair
    scores 0.07 and is still missed; that recall gap is recorded in
    tests/live-validation-b3.md, not hidden by lowering the floor to
    it)."""
    done = detect_conflicts(findings)
    done_keys = {
        (c["side_a"].get("citation"), c["side_b"].get("citation"))
        for c in done
    }
    candidates = []
    for i, first in enumerate(findings):
        for second in findings[i + 1:]:
            if first.get("source_id") == second.get("source_id"):
                continue
            key = (first.get("citation"), second.get("citation"))
            if key in done_keys:
                continue
            if _overlap(first.get("statement") or "",
                        second.get("statement") or "") >= 0.15:
                candidates.append((first, second))
    return candidates


def model_conflict_check(primary, backup, findings, budget, kill, trace):
    """One batched model call over candidate pairs. Returns a list of
    additional conflict dicts (detected_by "model"). A model conflict
    counts only when it names both citations and states the point of
    disagreement. Never raises: on failure returns ([], [note])."""
    candidates = _candidate_pairs(findings)
    if not candidates:
        return [], []
    by_citation = {f.get("citation"): f for f in findings}
    # Fallback lookup by statement text: a model may echo the finding
    # text instead of the citation ID (observed live on 2026-11-28
    # before the prompt named the ID format). A conflict still counts
    # only when both sides resolve to real findings and the point is
    # stated.
    by_statement = {(f.get("statement") or "").strip(): f
                    for f in findings}
    lines = []
    for first, second in candidates:
        lines.append("- [%s] %s\n  [%s] %s"
                     % (first.get("citation"), first.get("statement"),
                        second.get("citation"), second.get("statement")))
    prompt = SYNTH_PROMPT % "\n".join(lines)
    try:
        kill.check("synthesize (model conflict check)")
        result, client_name, fb_notes = complete_with_fallback(
            primary, backup, prompt, system=SYNTH_SYSTEM,
            max_tokens=SYNTH_MAX_TOKENS)
    except RateLimited as exc:
        trace.log_ledger("synth_model_check_failed", str(exc))
        return [], ["model conflict check unavailable: %s" % exc]
    tokens = (result.get("prompt_tokens", 0)
              + result.get("completion_tokens", 0))
    budget.spend_tokens(tokens)
    text = result.get("text") or ""
    parsed = _extract_json_object(text)
    pair_list = None
    if isinstance(parsed, dict) and isinstance(parsed.get("pairs"), list):
        pair_list = parsed["pairs"]
    elif isinstance(parsed, list):
        pair_list = parsed
    if pair_list is None:
        # Fall back to a full JSON parse: the model may return a bare
        # [...] list, which _extract_json_object (brace scanner) cannot
        # return — it yields the first inner object instead (observed
        # live 2026-11-28).
        cleaned = re.sub(r"```(?:json)?", "", text).strip()
        try:
            raw = json.loads(cleaned)
        except ValueError:
            raw = None
        if isinstance(raw, list):
            pair_list = raw
        elif isinstance(raw, dict) and isinstance(raw.get("pairs"), list):
            pair_list = raw["pairs"]
    if pair_list is None:
        trace.log_ledger("synth_model_check_failed",
                         "model reply was not parseable JSON")
        return [], ["model conflict check reply was not parseable JSON"]
    added = []
    for item in pair_list:
        if not isinstance(item, dict) or not item.get("conflict"):
            continue
        side_a = (by_citation.get(item.get("a"))
                  or by_statement.get((item.get("a") or "").strip()))
        side_b = (by_citation.get(item.get("b"))
                  or by_statement.get((item.get("b") or "").strip()))
        point = (item.get("point") or "").strip()
        if side_a is None or side_b is None or not point:
            continue
        added.append({
            "point": point,
            "side_a": side_a,
            "side_b": side_b,
            "status": "unresolved",
            "detected_by": "model",
            "evidence": "model conflict check (%s)" % client_name,
        })
    trace.log_call("synthesize_model_check",
                   {"pairs": len(candidates)},
                   {"conflicts": len(added), "model": client_name,
                    # B5 fix (e): the trace records WHY the call fell
                    # back (or that it did not).
                    "fallback_notes": fb_notes},
                   tokens=tokens)
    return added, []


def _matches_group(finding, question_words):
    """Does this finding answer this sub-question? Two shared content
    words, or a kind match: a method finding answers a question about
    methods even when the wording shares only one content word
    ("mechanisms")."""
    statement_words = set(_swords(finding.get("statement") or ""))
    if len(statement_words & question_words) >= 2:
        return True
    if "method" in question_words:
        return finding.get("kind") == "method"
    return False


def group_by_subquestion(findings, sub_questions):
    """Assign each finding to every sub-question it answers, by
    content-word overlap (>= 2 shared words). A finding can answer
    more than one sub-question, so it may appear in several groups;
    that is what keeps a sub-question from being marked unresolved
    when its evidence was grouped elsewhere. Unmatched findings go
    to "general". Returns a list of {"sub_question", "findings"} in
    plan order, plus a final "general" group when it is non-empty."""
    groups = [{"sub_question": q, "findings": []}
              for q in (sub_questions or [])]
    general = {"sub_question": "general", "findings": []}
    for finding in findings:
        matched = False
        for group in groups:
            if _matches_group(finding, set(_swords(group["sub_question"]))):
                group["findings"].append(finding)
                matched = True
        if not matched:
            general["findings"].append(finding)
    out = [g for g in groups if g["findings"]]
    if general["findings"]:
        out.append(general)
    return out


def synthesize(findings, events, primary=None, backup=None, budget=None,
               kill=None, trace=None, mock=True, topic="",
               sub_questions=None, source_count=0):
    """Merge verified findings into the briefing structure.

    findings are the verified set (kept + downgraded). Returns a
    synthesis dict: overview (each finding sentence carries a
    citation), grouped findings per sub-question, conflicts (side by
    side, both sides kept), unresolved sub-questions, and the
    auto_unverified numbers. In mock mode only the deterministic
    layers run; in live mode one batched model call checks the
    remaining candidate pairs for conflicts.
    """
    sub_questions = sub_questions or []
    grouped = group_by_subquestion(findings, sub_questions)
    conflicts = detect_conflicts(findings)
    notes = []
    if not mock and primary is not None and primary.name != "mock" \
            and budget is not None and kill is not None \
            and trace is not None:
        added, check_notes = model_conflict_check(
            primary, backup, findings, budget, kill, trace)
        conflicts.extend(added)
        notes.extend(check_notes)
    covered = {g["sub_question"] for g in grouped}
    unresolved = []
    for question in sub_questions:
        if question not in covered:
            if "disagree" in question.lower() and conflicts:
                continue  # the conflict list covers this sub-question
            unresolved.append(question)
    auto_unverified = []
    for finding in findings:
        reason = finding.get("reason") or ""
        if finding.get("status") == "unconfirmed" \
                and "auto_unverified" in reason:
            auto_unverified.append({
                "citation": finding.get("citation"),
                "statement": finding.get("statement"),
                "reason": reason,
            })
    # Overview: one run-summary sentence, then one cited sentence per
    # sub-question with findings, then "no evidence" lines for the
    # rest. A "no evidence" line is a statement about the run, not a
    # sourced claim, so it carries no citation by design.
    lines = ["The fetched evidence on \"%s\" covers %d source(s) and "
             "%d finding(s)." % (topic, source_count, len(findings))]
    for group in grouped:
        first = group["findings"][0]
        extra = ""
        if len(group["findings"]) > 1:
            extra = (" (and %d more finding(s) in this group, listed in "
                     "Key findings)") % (len(group["findings"]) - 1)
        lines.append("On %s: %s [%s]%s"
                     % (group["sub_question"], first["statement"],
                        first["citation"], extra))
    for question in unresolved:
        lines.append("For \"%s\": no evidence in the fetched sources."
                     % question)
    overview = " ".join(lines)
    return {
        "overview": overview,
        "grouped": grouped,
        "conflicts": conflicts,
        "unresolved": unresolved,
        "auto_unverified": auto_unverified,
        "notes": notes,
    }
