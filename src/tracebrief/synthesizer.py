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

M3 additions: a direct-answer section whose every sentence carries
one citation and passes the verifier before it ships; ContraCrow-style
Likert pairwise contradiction judgement over candidates found by word
overlap, entity/number/complexity anchoring, and same-sub-question
grouping (score > 8 confirmed, 6-8 possible disagreement, below 6 no
conflict); selective-answering counts (answered vs unresolved
sub-questions); and a verbalised-confidence field on direct-answer
sentences, collected but not thresholded (the 2023 calibration result
must be self-tested on current models before any threshold relies on
it).
"""

import json
import re

from tracebrief.extractor import _extract_json_object
from tracebrief.models import RateLimited, complete_with_fallback
from tracebrief.verifier import (_STOPWORDS, _numbers, _words,
                                verify_findings)

SYNTH_MAX_TOKENS = 8192
DIRECT_MAX_TOKENS = 8192
MAX_CANDIDATE_PAIRS = 10
LIKERT_CONFIRMED_THRESHOLD = 8
LIKERT_POSSIBLE_MIN = 6
DIRECT_MIN_SENTENCES = 3
DIRECT_MAX_SENTENCES = 6

_NEGATION = {
    "not", "no", "never", "fails", "failed", "cannot", "unable",
    "without", "lacks", "missing",
}

SYNTH_SYSTEM = (
    "You judge whether two research findings conflict. You are given "
    "pairs of findings, each with a citation, a statement and an "
    "excerpt. Score contradiction on an 11-point Likert scale: 0 means "
    "full agreement, 5 means no evidence or unrelated claims, 10 means "
    "direct contradiction about the same thing. Different wording for "
    "the same claim is agreement, not conflict. A pair that merely "
    "talks about different things scores 5. Mutually exclusive claims "
    "about the same scope, direction, causal explanation, or numeric "
    "value score 9-10 even when the wording differs; hedged or "
    "partially overlapping scope differences score 6-8. Quote the "
    "words that disagree when the score is 6 or higher."
)

SYNTH_PROMPT = """Judge each pair below on the 0-10 Likert contradiction scale (0 full agreement, 5 no evidence or unrelated, 10 direct contradiction). For each pair give the score, the point of disagreement (or "" when there is none), and a one-sentence reason.

Output JSON only, no other text. "a" and "b" are the citation IDs in
square brackets (for example "paper-01:E2"), NOT the finding text:
{"pairs": [{"a": "paper-01:E2", "b": "paper-02:E1", "likert": 9, "point": "...", "reason": "..."}]}

Pairs:
%s
"""

DIRECT_SYSTEM = (
    "You write the direct answer at the top of a research brief. Use "
    "only the verified findings given; never add background knowledge. "
    "Every sentence must be supported by exactly one cited finding. "
    "If the findings disagree, say so instead of picking a winner. If "
    "the evidence is thin, say what is not established."
)

DIRECT_PROMPT = """Research question: %s

Sub-questions:
%s

Unresolved sub-questions (no evidence fetched): %s
Confirmed conflicts among findings: %s

Verified findings (citation, statement, excerpt):
%s

Write a direct answer to the research question in 3-6 sentences. Each
sentence must closely follow ONE finding above and cite it. Do not
merge claims from different findings into one sentence. Report your
own confidence in each sentence as a number from 0 to 1.

Output JSON only, no other text:
{"sentences": [{"text": "...", "citation": "paper-01:E2", "confidence": 0.8}]}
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


_GENERIC_CAPITALS = {
    "the", "this", "that", "these", "those", "we", "our", "it", "in",
    "for", "a", "an", "however", "overall", "results", "result",
    "experiments", "experiment", "attention", "model", "models",
    "method", "methods", "approach", "paper", "study", "work",
}

_METRIC_WORDS = {
    "accuracy", "bleu", "f1", "perplexity", "latency", "throughput",
    "precision", "recall", "score", "error", "errors", "performance",
    "memory", "cost", "complexity", "parameters", "tokens",
    "operations", "speed", "quality", "reliability",
}

_UNIT_RE = re.compile(
    r"\d[\d,]*\.?\d*\s*(%|percent|billion|million|thousand|ms|seconds?|"
    r"tokens?|parameters?|bleu|points?|x|times)\b", re.IGNORECASE)


def _complexity_anchors(text):
    """Normalised complexity-class anchors, so paraphrases of the same
    growth rate share an anchor ("square of the length" and "O(N^2)"
    both anchor to complexity:quadratic) and different classes anchor
    to the same family (complexity) for candidate generation."""
    lowered = (text or "").lower().replace("²", "^2").replace("³", "^3")
    anchors = set()
    patterns = [
        ("quadratic", r"quadratic|square of|n\s*\^\s*2|n-squared|"
                      r"squared (?:in|with)"),
        ("linear", r"\blinear\b|o\(n\)(?!\s*\^)|proportional to (?:the )?"
                   r"(?:sequence )?length"),
        ("cubic", r"cubic|n\s*\^\s*3"),
        ("logarithmic", r"logarithmic|o\(log"),
        ("constant", r"constant (?:time|memory|cost)|o\(1\)"),
    ]
    for name, pattern in patterns:
        if re.search(pattern, lowered):
            anchors.add("complexity:" + name)
            anchors.add("complexity-family")
    return anchors


def _entity_anchors(finding):
    """Entity anchors for candidate generation: extractor entities when
    present, quoted phrases, acronyms, and capitalised name phrases.
    Generic sentence-opening capitals are filtered out."""
    anchors = set()
    for entity in finding.get("entities") or []:
        cleaned = " ".join(_swords(str(entity)))
        if cleaned:
            anchors.add("entity:" + cleaned)
    text = finding.get("statement") or ""
    for quoted in re.findall(r'"([^"]{3,60})"', text):
        cleaned = " ".join(_swords(quoted))
        if cleaned:
            anchors.add("entity:" + cleaned)
    for acronym in re.findall(r"\b[A-Z]{2,}[A-Z0-9]*\b", text):
        anchors.add("entity:" + acronym.lower())
    for phrase in re.findall(
            r"\b[A-Z][A-Za-z0-9]+(?:[- ][A-Z][A-Za-z0-9]+)*\b", text):
        words = [w for w in re.split(r"[- ]", phrase)
                 if w.lower() not in _GENERIC_CAPITALS]
        if not words:
            continue
        anchors.add("entity:" + " ".join(w.lower() for w in words))
        for word in words:
            if len(word) >= 4:
                anchors.add("entity:" + word.lower())
    return anchors


def _metric_anchors(text):
    """Metric/unit anchors: shared measurement vocabulary and shared
    number units. A pair reporting the same metric with different
    numbers is a candidate even when the wording differs."""
    anchors = set()
    words = set(_swords(text))
    for metric in _METRIC_WORDS & words:
        anchors.add("metric:" + metric)
    for unit in _UNIT_RE.findall(text or ""):
        anchors.add("unit:" + unit.lower().rstrip("s"))
    return anchors


def _finding_anchors(finding):
    text = finding.get("statement") or ""
    return (_entity_anchors(finding) | _metric_anchors(text)
            | _complexity_anchors(text))


def classify_likert(score):
    """Likert band: >8 confirmed conflict, 6-8 possible disagreement,
    below 6 no conflict (5 is the no-evidence band)."""
    if score is None:
        return "unjudged"
    if score > LIKERT_CONFIRMED_THRESHOLD:
        return "confirmed"
    if score >= LIKERT_POSSIBLE_MIN:
        return "possible"
    return "none"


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


def _candidate_pairs(findings, sub_questions=None,
                     limit=MAX_CANDIDATE_PAIRS):
    """Pairs worth a model judgement, ranked and capped.

    Candidate routes (M3): word overlap >= 0.15 (the B3 route; the
    0.15 floor is calibrated on real data where the most similar
    cross-source pair scores 0.22), shared entity anchors, shared
    metric/unit anchors, shared complexity anchors (the paraphrase
    route: "square of the length" vs "O(N^2)" share almost no
    content words but anchor to the same complexity class), and
    same-sub-question grouping with at least two shared content
    words. Deterministic conflicts are excluded (already decided).
    Returns [(first, second, meta)] with meta carrying the candidate
    reasons and rank score; at most `limit` pairs, best first.
    """
    done = detect_conflicts(findings)
    done_keys = {
        (c["side_a"].get("citation"), c["side_b"].get("citation"))
        for c in done
    }
    questions_by_citation = {}
    if sub_questions:
        for group in group_by_subquestion(findings, sub_questions):
            if group["sub_question"] == "general":
                continue
            for finding in group["findings"]:
                questions_by_citation.setdefault(
                    finding.get("citation"), set()).add(
                        group["sub_question"])
    anchors = [_finding_anchors(f) for f in findings]
    scored = []
    seen = set()
    for i, first in enumerate(findings):
        for j in range(i + 1, len(findings)):
            second = findings[j]
            if first.get("source_id") == second.get("source_id"):
                continue
            key = (first.get("citation"), second.get("citation"))
            if key in done_keys or key in seen:
                continue
            a = first.get("statement") or ""
            b = second.get("statement") or ""
            overlap = _overlap(a, b)
            shared_words = set(_swords(a)) & set(_swords(b))
            shared_anchors = anchors[i] & anchors[j]
            entity_hits = sorted(x for x in shared_anchors
                                 if x.startswith("entity:"))
            metric_hits = sorted(x for x in shared_anchors
                                 if x.startswith(("metric:", "unit:")))
            complexity_hits = sorted(x for x in shared_anchors
                                     if x.startswith("complexity"))
            same_question = bool(
                questions_by_citation.get(first.get("citation"), set())
                & questions_by_citation.get(second.get("citation"),
                                            set()))
            reasons = []
            score = overlap
            if overlap >= 0.15:
                reasons.append("word-overlap %.2f" % overlap)
            if entity_hits:
                reasons.append("shared entity: %s"
                               % ", ".join(entity_hits[:3]))
                score += min(0.45, 0.15 * len(entity_hits))
            if metric_hits:
                reasons.append("shared metric/unit: %s"
                               % ", ".join(metric_hits[:3]))
                score += 0.25
            if complexity_hits:
                reasons.append("shared complexity anchor: %s"
                               % ", ".join(complexity_hits[:3]))
                score += 0.3
            if same_question and len(shared_words) >= 2:
                reasons.append("same sub-question")
                score += 0.2
            if (_has_negation(a) != _has_negation(b)
                    and len(shared_words) >= 3):
                reasons.append("negation opposition")
                score += 0.15
            nums_a, nums_b = _numbers(a), _numbers(b)
            if nums_a and nums_b and nums_a != nums_b and (
                    entity_hits or metric_hits):
                reasons.append("different numbers on a shared anchor")
                score += 0.2
            if not reasons:
                continue
            seen.add(key)
            scored.append((score, first, second,
                           {"reasons": reasons, "score": round(score, 3),
                            "overlap": round(overlap, 3)}))
    scored.sort(key=lambda item: -item[0])
    return [(first, second, meta)
            for _score, first, second, meta in scored[:limit]]


def _parse_pair_list(text):
    """Parse a model reply into a list of pair dicts, tolerating a
    {"pairs": [...]} wrapper, a bare [...] list, and code fences."""
    parsed = _extract_json_object(text)
    if isinstance(parsed, dict) and isinstance(parsed.get("pairs"), list):
        return parsed["pairs"]
    if isinstance(parsed, list):
        return parsed
    cleaned = re.sub(r"```(?:json)?", "", text or "").strip()
    try:
        raw = json.loads(cleaned)
    except ValueError:
        return None
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("pairs"), list):
        return raw["pairs"]
    return None


def judge_conflict_pairs(primary, backup, pairs, budget, kill, trace):
    """One batched Likert judgement over explicit candidate pairs.

    pairs is [(first, second, meta)] (meta may be {}). Returns a dict:
    {"conflicts": [...], "possible": [...], "notes": [...],
     "summary": {"candidate_pairs", "judged_pairs", "confirmed",
                 "possible", "max_likert", "model"}}.
    Confirmed = Likert > 8; possible = 6-8 (presented as possible
    disagreement, never counted as a confirmed conflict). A legacy
    boolean "conflict" reply is still accepted (true -> 9, false ->
    5) so recorded fixtures keep working. Never raises on model
    failure: returns empty lists, a note, and a summary with
    judged_pairs 0."""
    summary = {"candidate_pairs": len(pairs), "judged_pairs": 0,
               "confirmed": 0, "possible": 0, "max_likert": None,
               "model": None}
    if not pairs:
        return {"conflicts": [], "possible": [], "notes": [],
                "summary": summary}
    by_citation = {}
    by_statement = {}
    for first, second, _meta in pairs:
        for finding in (first, second):
            by_citation[finding.get("citation")] = finding
            by_statement[(finding.get("statement") or "").strip()] = finding
    lines = []
    for first, second, _meta in pairs:
        lines.append(
            "- [%s] %s\n  Excerpt: %s\n  [%s] %s\n  Excerpt: %s"
            % (first.get("citation"), first.get("statement"),
               (first.get("excerpt") or "")[:400],
               second.get("citation"), second.get("statement"),
               (second.get("excerpt") or "")[:400]))
    prompt = SYNTH_PROMPT % "\n".join(lines)
    try:
        kill.check("synthesize (model conflict check)")
        result, client_name, fb_notes = complete_with_fallback(
            primary, backup, prompt, system=SYNTH_SYSTEM,
            max_tokens=SYNTH_MAX_TOKENS)
    except RateLimited as exc:
        trace.log_ledger("synth_model_check_failed", str(exc))
        return {"conflicts": [], "possible": [],
                "notes": ["model conflict check unavailable: %s" % exc],
                "summary": summary}
    tokens = (result.get("prompt_tokens", 0)
              + result.get("completion_tokens", 0))
    budget.spend_tokens(tokens)
    pair_list = _parse_pair_list(result.get("text") or "")
    if pair_list is None:
        trace.log_ledger("synth_model_check_failed",
                         "model reply was not parseable JSON")
        return {"conflicts": [], "possible": [],
                "notes": ["model conflict check reply was not "
                          "parseable JSON"],
                "summary": summary}
    meta_by_key = {}
    for first, second, meta in pairs:
        meta_by_key[(first.get("citation"),
                     second.get("citation"))] = meta or {}
        meta_by_key[(second.get("citation"),
                     first.get("citation"))] = meta or {}
    conflicts, possible, judged_keys = [], [], set()
    max_likert = None
    for item in pair_list:
        if not isinstance(item, dict):
            continue
        side_a = (by_citation.get(item.get("a"))
                  or by_statement.get((item.get("a") or "").strip()))
        side_b = (by_citation.get(item.get("b"))
                  or by_statement.get((item.get("b") or "").strip()))
        if side_a is None or side_b is None:
            continue
        key = (side_a.get("citation"), side_b.get("citation"))
        if key in judged_keys or (key[1], key[0]) in judged_keys:
            continue
        score = item.get("likert")
        if score is None and "conflict" in item:
            score = 9 if item.get("conflict") else 5
        try:
            score = float(score)
        except (TypeError, ValueError):
            continue
        score = max(0.0, min(10.0, score))
        if score == int(score):
            score = int(score)
        judged_keys.add(key)
        max_likert = score if max_likert is None else max(max_likert,
                                                           score)
        band = classify_likert(score)
        if band == "none":
            continue
        point = (item.get("point") or "").strip()
        if not point:
            continue
        record = {
            "point": point,
            "side_a": side_a,
            "side_b": side_b,
            "status": "unresolved",
            "detected_by": "model",
            "likert_score": score,
            "judgement_reason": (item.get("reason") or "").strip(),
            "candidate_reasons": meta_by_key.get(key, {}).get(
                "reasons", []),
            "evidence": "Likert contradiction judgement %s/10 (%s)"
                        % (score, client_name),
        }
        if band == "confirmed":
            conflicts.append(record)
        else:
            possible.append(record)
    summary.update({
        "judged_pairs": len(judged_keys),
        "confirmed": len(conflicts),
        "possible": len(possible),
        "max_likert": max_likert,
        "model": client_name,
    })
    notes = []
    if len(judged_keys) < len(pairs):
        notes.append("model judged %d of %d candidate pairs"
                     % (len(judged_keys), len(pairs)))
    trace.log_call("synthesize_model_check",
                   {"pairs": len(pairs)},
                   {"conflicts": len(conflicts),
                    "possible_disagreements": len(possible),
                    "judged_pairs": len(judged_keys),
                    "max_likert": max_likert,
                    "model": client_name,
                    # B5 fix (e): the trace records WHY the call fell
                    # back (or that it did not).
                    "fallback_notes": fb_notes},
                   tokens=tokens)
    return {"conflicts": conflicts, "possible": possible,
            "notes": notes, "summary": summary}


def model_conflict_check(primary, backup, findings, budget, kill, trace,
                         sub_questions=None):
    """Backward-compatible wrapper: (confirmed conflicts, notes).
    The full judgement (possible disagreements + summary) is
    available from judge_conflict_pairs via synthesize()."""
    pairs = _candidate_pairs(findings, sub_questions=sub_questions)
    outcome = judge_conflict_pairs(primary, backup, pairs, budget,
                                   kill, trace)
    return outcome["conflicts"], outcome["notes"]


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


def _direct_fallback_sentences(findings, grouped):
    """Deterministic direct-answer sentences from verified findings:
    group leaders first, then remaining kept findings, distinct
    citations, research-question statements skipped. Used in mock
    mode and when the model generation fails; labelled as such, with
    confidence None (no verbalised confidence was elicited)."""
    ordered, seen = [], set()
    pools = []
    for group in grouped or []:
        if group.get("findings"):
            pools.append(group["findings"][0])
    pools.extend(findings)
    for finding in pools:
        citation = finding.get("citation")
        if not citation or citation in seen:
            continue
        if finding.get("kind") == "research_question":
            continue
        seen.add(citation)
        ordered.append({
            "text": (finding.get("statement") or "").strip(),
            "citation": citation,
            "confidence": None,
        })
        if len(ordered) >= 4:
            break
    return ordered


def _parse_direct_sentences(text, findings):
    """Validate model direct-answer sentences against the verified
    finding set: known citation, distinct citations, 0-1 confidence
    (invalid confidence becomes None, never invented), citation
    markers stripped from the sentence text."""
    parsed = _extract_json_object(text or "")
    rows = None
    if isinstance(parsed, dict) and isinstance(parsed.get("sentences"),
                                               list):
        rows = parsed["sentences"]
    elif isinstance(parsed, list):
        rows = parsed
    if rows is None:
        cleaned = re.sub(r"```(?:json)?", "", text or "").strip()
        try:
            raw = json.loads(cleaned)
        except ValueError:
            return None
        if isinstance(raw, list):
            rows = raw
        elif isinstance(raw, dict) and isinstance(raw.get("sentences"),
                                                  list):
            rows = raw["sentences"]
    if rows is None:
        return None
    known = {f.get("citation") for f in findings}
    sentences, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        citation = row.get("citation")
        sentence = re.sub(r"\[[^\]]+:[^\]]+\]", "",
                          row.get("text") or "").strip()
        sentence = re.sub(r"\s+", " ", sentence)
        if citation not in known or citation in seen or not sentence:
            continue
        confidence = row.get("confidence")
        try:
            confidence = float(confidence)
            if not 0.0 <= confidence <= 1.0:
                confidence = None
        except (TypeError, ValueError):
            confidence = None
        seen.add(citation)
        sentences.append({"text": sentence, "citation": citation,
                          "confidence": confidence})
        if len(sentences) >= DIRECT_MAX_SENTENCES:
            break
    return sentences


def build_direct_answer(topic, findings, events, grouped, unresolved,
                        conflicts, primary=None, backup=None,
                        budget=None, kill=None, trace=None, mock=True,
                        sub_questions=None):
    """Direct answer: 3-6 cited sentences, each verified before it
    ships. Live mode generates with one model call over the verified
    findings; mock mode (and generation failure) assembles
    deterministically from finding statements. Every sentence then
    goes through verify_findings: kept ships clean, downgraded ships
    labelled unconfirmed, dropped does not ship and is recorded.
    When nothing ships, the section says the evidence is
    insufficient instead of inventing an answer."""
    notes = []
    generated_by = "deterministic"
    sentences = []
    if not findings:
        return {
            "status": "insufficient_evidence",
            "text": ("The fetched evidence is insufficient to answer "
                     "this question directly."),
            "sentences": [],
            "dropped": [],
            "generated_by": generated_by,
            "notes": ["no verified findings to answer from"],
            "confidence_note": _CONFIDENCE_NOTE,
        }
    if not mock and primary is not None and primary.name != "mock" \
            and budget is not None and kill is not None \
            and trace is not None:
        prompt_findings = []
        seen = set()
        pools = []
        for group in grouped or []:
            pools.extend(group.get("findings") or [])
        pools.extend(findings)
        for finding in pools:
            if finding.get("citation") in seen:
                continue
            seen.add(finding.get("citation"))
            prompt_findings.append(finding)
            if len(prompt_findings) >= 18:
                break
        lines = ["- [%s] %s\n  Excerpt: %s"
                 % (f.get("citation"), f.get("statement"),
                    (f.get("excerpt") or "")[:500])
                 for f in prompt_findings]
        prompt = DIRECT_PROMPT % (
            topic,
            "\n".join("- " + q for q in (sub_questions or []))
            or "- (none)",
            "; ".join(unresolved) or "none",
            "; ".join(c.get("point", "") for c in conflicts) or "none",
            "\n".join(lines))
        try:
            kill.check("synthesize (direct answer)")
            result, client_name, fb_notes = complete_with_fallback(
                primary, backup, prompt, system=DIRECT_SYSTEM,
                max_tokens=DIRECT_MAX_TOKENS)
            tokens = (result.get("prompt_tokens", 0)
                      + result.get("completion_tokens", 0))
            budget.spend_tokens(tokens)
            parsed = _parse_direct_sentences(result.get("text") or "",
                                             findings)
            if parsed:
                sentences = parsed
                generated_by = "model:%s" % client_name
                if len(sentences) < DIRECT_MIN_SENTENCES:
                    notes.append("model returned %d direct-answer "
                                 "sentence(s), below the %d-sentence "
                                 "target" % (len(sentences),
                                             DIRECT_MIN_SENTENCES))
            else:
                notes.append("direct-answer model reply unusable; "
                             "deterministic assembly used")
            trace.log_call(
                "direct_answer",
                {"findings_offered": len(prompt_findings)},
                {"sentences": len(sentences), "model": client_name,
                 "fallback_notes": fb_notes},
                tokens=tokens)
        except RateLimited as exc:
            notes.append("direct-answer model call unavailable (%s); "
                         "deterministic assembly used" % exc)
            trace.log_ledger("direct_answer_failed", str(exc))
    if not sentences:
        sentences = _direct_fallback_sentences(findings, grouped)
        if generated_by == "deterministic" and not mock:
            notes.append("direct answer assembled deterministically "
                         "from verified findings")
    # Verify every sentence against its cited excerpt. Events are the
    # fetched set; when the caller supplied none (unit tests), the
    # verified findings themselves define the set.
    verification_events = events or [
        {"source_id": f.get("source_id"),
         "event_id": (f.get("citation") or ":").split(":", 1)[-1],
         "excerpt": f.get("excerpt", "")}
        for f in findings
    ]
    by_citation = {f.get("citation"): f for f in findings}
    draft = []
    for index, sentence in enumerate(sentences):
        finding = by_citation[sentence["citation"]]
        draft.append({
            "statement": sentence["text"],
            "citation": sentence["citation"],
            "excerpt": finding.get("excerpt", ""),
            "source_id": finding.get("source_id"),
            "kind": "direct_answer",
            "confidence": sentence.get("confidence"),
            "direct_index": index,
        })
    verdict = verify_findings(draft, verification_events, primary,
                              backup, budget, kill, trace, mock=mock)
    notes.extend(verdict.get("notes") or [])
    shipped = []
    for item in verdict["kept"] + verdict["downgraded"]:
        shipped.append({
            "text": item["statement"],
            "citation": item["citation"],
            "excerpt": item.get("excerpt", ""),
            "confidence": item.get("confidence"),
            "verdict": ("kept" if item.get("status") == "kept"
                        else "downgraded"),
            "reason": item.get("reason", ""),
            "direct_index": item.get("direct_index"),
        })
    shipped.sort(key=lambda s: (s["direct_index"] is None,
                                s["direct_index"]))
    dropped = []
    remaining = list(sentences)
    for item in verdict["dropped"]:
        match = None
        for candidate in remaining:
            if candidate["text"] == item.get("claim"):
                match = candidate
                break
        if match is not None:
            remaining.remove(match)
        dropped.append({
            "text": item.get("claim", ""),
            "citation": match["citation"] if match else None,
            "confidence": match.get("confidence") if match else None,
            "verdict": "dropped",
            "reason": item.get("reason", ""),
        })
    if shipped:
        parts = []
        for sentence in shipped:
            part = "%s [%s]" % (sentence["text"], sentence["citation"])
            if sentence["verdict"] == "downgraded":
                part += " (unconfirmed: %s)" % sentence["reason"]
            parts.append(part)
        text = " ".join(parts)
        status = ("partial" if dropped or any(
            s["verdict"] == "downgraded" for s in shipped)
            else "answered")
    else:
        text = ("The fetched evidence is insufficient to answer this "
                "question directly.")
        status = "insufficient_evidence"
        notes.append("all %d direct-answer sentence(s) were dropped "
                     "by the verifier" % len(dropped))
    if trace is not None:
        trace.log_call(
            "direct_answer_verified",
            {"sentences": len(sentences)},
            {"status": status, "shipped": len(shipped),
             "dropped": len(dropped), "generated_by": generated_by})
    return {
        "status": status,
        "text": text,
        "sentences": shipped,
        "dropped": dropped,
        "generated_by": generated_by,
        "notes": notes,
        "confidence_note": _CONFIDENCE_NOTE,
    }


_CONFIDENCE_NOTE = (
    "Verbalised confidence is the model's self-report, collected "
    "only; no threshold uses it. The 2023 calibration result "
    "(Tian et al., EMNLP 2023) must be self-tested on current "
    "models before any threshold relies on it."
)


def synthesize(findings, events, primary=None, backup=None, budget=None,
               kill=None, trace=None, mock=True, topic="",
               sub_questions=None, source_count=0):
    """Merge verified findings into the briefing structure.

    findings are the verified set (kept + downgraded). Returns a
    synthesis dict: direct answer (cited, verified sentences),
    overview, grouped findings per sub-question, confirmed conflicts
    (side by side, both sides kept), possible disagreements (Likert
    6-8, not counted as confirmed), the conflict-judgement summary,
    unresolved sub-questions, selective-answering counts, and the
    auto_unverified numbers. In mock mode only the deterministic
    layers run; in live mode one batched model call judges candidate
    conflict pairs and one generates the direct answer.
    """
    sub_questions = sub_questions or []
    grouped = group_by_subquestion(findings, sub_questions)
    conflicts = detect_conflicts(findings)
    possible = []
    notes = []
    pairs = _candidate_pairs(findings, sub_questions=sub_questions)
    judgement = {"candidate_pairs": len(pairs), "judged_pairs": 0,
                 "confirmed": 0, "possible": 0, "max_likert": None,
                 "model": None,
                 "deterministic_conflicts": len(conflicts)}
    if not mock and primary is not None and primary.name != "mock" \
            and budget is not None and kill is not None \
            and trace is not None:
        outcome = judge_conflict_pairs(primary, backup, pairs, budget,
                                       kill, trace)
        conflicts.extend(outcome["conflicts"])
        possible = outcome["possible"]
        notes.extend(outcome["notes"])
        judgement.update(outcome["summary"])
        judgement["deterministic_conflicts"] = (
            len(conflicts) - outcome["summary"]["confirmed"])
    covered = {g["sub_question"] for g in grouped}
    unresolved = []
    for question in sub_questions:
        if question not in covered:
            if "disagree" in question.lower() and conflicts:
                continue  # the conflict list covers this sub-question
            unresolved.append(question)
    answered_questions = [q for q in sub_questions
                          if q not in unresolved]
    selective = {
        "answered": len(answered_questions),
        "unresolved": len(unresolved),
        "total": len(sub_questions),
        "answered_questions": answered_questions,
        "unresolved_questions": list(unresolved),
    }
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
    direct_answer = build_direct_answer(
        topic, findings, events, grouped, unresolved, conflicts,
        primary, backup, budget, kill, trace, mock=mock,
        sub_questions=sub_questions)
    notes.extend(direct_answer.get("notes") or [])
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
        "direct_answer": direct_answer,
        "overview": overview,
        "grouped": grouped,
        "conflicts": conflicts,
        "possible_disagreements": possible,
        "conflict_judgement": judgement,
        "unresolved": unresolved,
        "selective_answering": selective,
        "auto_unverified": auto_unverified,
        "notes": notes,
    }
