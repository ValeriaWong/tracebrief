"""CRAG-style three-state retrieval evaluation (M2).

Mechanism borrowed from CRAG (arXiv:2401.15884; see
docs/research-notes-202612.md shortlist item 2): after the first fetch
round, grade what was retrieved and act on the grade — Correct (use
it), Ambiguous (use plus corrective search), Incorrect (discard and
search). The original evaluator is a fine-tuned T5; here it is one
batched model call scoring each fetched paper source 0-10 for
relevance to the topic and naming which sub-questions it helps with.
Thresholds are rules, in constants below.

Scope guards (deliberate):
- Only paper sources are evaluated. Local files and video sources
  (Trap Pack inputs, inbox arrivals) are never scored or excluded by
  CRAG; their guardrails are classification and quarantine.
- At most one corrective round, capped searches and capped added
  sources, all counted against the run budget by the caller.
- An excluded (Incorrect) source is flagged in the brief and its
  events never reach the synthesizer, but its fetch receipt stays in
  sources.json: the run never pretends it did not fetch it.
- Evaluator failure (model down, unparseable reply) skips CRAG with a
  ledger note. It never blocks or fails the run.
"""

import json

from tracebrief.models import RateLimited, complete_with_fallback

# Score thresholds (0-10 relevance). A sub-question's state comes from
# the best score among sources covering it; a source scoring below
# AMBIGUOUS_MIN_SCORE is excluded as off-topic.
CORRECT_MIN_SCORE = 7
AMBIGUOUS_MIN_SCORE = 4
MAX_CORRECTIVE_SOURCES = 3
MAX_CORRECTIVE_SEARCHES = 3
EVALUATOR_MAX_TOKENS = 8192
SNIPPET_CHARS = 1200


def state_for_score(score):
    """Three-state grade for one score (None = no covering source)."""
    if score is None:
        return "incorrect"
    if score >= CORRECT_MIN_SCORE:
        return "correct"
    if score >= AMBIGUOUS_MIN_SCORE:
        return "ambiguous"
    return "incorrect"


def compute_states(sub_question_details, evaluations):
    """Per-sub-question state from source evaluations.

    evaluations: {source_id: {"score": int, "covers": [indexes]}}.
    Returns [{index, question, best_score, state, covering_sources}].
    """
    states = []
    for idx, detail in enumerate(sub_question_details):
        covering = [sid for sid, ev in evaluations.items()
                    if idx in (ev.get("covers") or [])]
        scores = [evaluations[sid]["score"] for sid in covering
                  if evaluations[sid].get("score") is not None]
        best = max(scores) if scores else None
        states.append({
            "index": idx,
            "question": detail["question"],
            "best_score": best,
            "state": state_for_score(best),
            "covering_sources": covering,
        })
    return states


def excluded_sources(evaluations):
    """Source ids graded Incorrect (score below the ambiguous floor)."""
    return [sid for sid, ev in evaluations.items()
            if ev.get("score") is not None
            and ev["score"] < AMBIGUOUS_MIN_SCORE]


def corrective_targets(states):
    """Sub-question indexes needing corrective search, worst first."""
    needy = [s for s in states if s["state"] != "correct"]
    needy.sort(key=lambda s: (0 if s["state"] == "incorrect" else 1,
                              s["best_score"] if s["best_score"] is not None
                              else -1))
    return [s["index"] for s in needy][:MAX_CORRECTIVE_SEARCHES]


def parse_evaluation(text, source_ids, n_questions):
    """Parse the evaluator's JSON list into {source_id: evaluation}.

    Rows for unknown sources are ignored; a known source missing from
    the reply gets score None (treated as not covering anything, and
    not excluded — absence of a grade is not a failing grade).
    Raises ValueError when no usable list is present.
    """
    start = text.find("[")
    end = text.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("no JSON list in evaluator reply")
    rows = json.loads(text[start:end + 1])
    if not isinstance(rows, list):
        raise ValueError("evaluator reply is not a list")
    evaluations = {sid: {"score": None, "covers": []}
                   for sid in source_ids}
    for row in rows:
        if not isinstance(row, dict):
            continue
        sid = row.get("source_id")
        if sid not in evaluations:
            continue
        try:
            score = int(row.get("score"))
        except (TypeError, ValueError):
            continue
        score = max(0, min(10, score))
        covers = []
        for idx in row.get("covers") or []:
            if isinstance(idx, int) and 0 <= idx < n_questions:
                covers.append(idx)
        evaluations[sid] = {"score": score, "covers": covers}
    return evaluations


def evaluate_sources(topic, sub_question_details, sources_info,
                     primary, backup, budget, kill, trace, round_no=1):
    """One batched evaluator call. Returns evaluations dict or None.

    sources_info: [{source_id, title, text}] for fetched paper
    sources. None means CRAG is skipped this round (reason logged);
    BudgetExceeded and KillRequested propagate.
    """
    if not sources_info or not sub_question_details:
        return None
    questions = "\n".join(
        "%d. %s" % (i, d["question"])
        for i, d in enumerate(sub_question_details))
    blocks = []
    for info in sources_info:
        blocks.append(
            "SOURCE %s\nTITLE: %s\nABSTRACT SNIPPET: %s"
            % (info["source_id"], info.get("title") or "",
               (info.get("text") or "")[:SNIPPET_CHARS]))
    prompt = (
        "You are grading retrieved papers for a research brief.\n"
        "TOPIC: %s\n"
        "SUB-QUESTIONS:\n%s\n\n"
        "For each source below, score 0-10 how relevant it is to the "
        "topic (10 = directly answers part of it, 7-9 = clearly "
        "useful, 4-6 = tangential or partial, 0-3 = off-topic), and "
        "list the indexes of sub-questions it helps answer. Judge "
        "only from the title and snippet given. Reply with ONLY a "
        "JSON list: [{\"source_id\": \"...\", \"score\": 8, "
        "\"covers\": [0, 2]}, ...]\n\n%s"
        % (topic, questions, "\n\n".join(blocks)))
    kill.check("crag evaluate round %d" % round_no)
    budget.check("crag evaluate round %d" % round_no)
    budget.spend_call()
    try:
        result, client_name, notes = complete_with_fallback(
            primary, backup, prompt, max_tokens=EVALUATOR_MAX_TOKENS)
    except RateLimited as exc:
        trace.log_ledger("crag_skipped",
                         "round %d evaluator unavailable: %s"
                         % (round_no, exc))
        return None
    tokens = (result.get("prompt_tokens", 0)
              + result.get("completion_tokens", 0))
    budget.spend_tokens(tokens)
    try:
        evaluations = parse_evaluation(
            result["text"], [s["source_id"] for s in sources_info],
            len(sub_question_details))
    except ValueError as exc:
        trace.log_ledger("crag_skipped",
                         "round %d evaluator reply unusable: %s"
                         % (round_no, exc))
        return None
    states = compute_states(sub_question_details, evaluations)
    trace.log_call(
        "crag_evaluate",
        {"round": round_no, "sources": len(sources_info)},
        {"client": client_name, "fallback_notes": notes,
         "scores": {sid: ev["score"] for sid, ev in evaluations.items()},
         "states": [{"index": s["index"], "state": s["state"],
                     "best_score": s["best_score"]} for s in states]},
        tokens=tokens)
    trace.log_ledger(
        "crag_round_%d" % round_no,
        "states=%s excluded=%s"
        % (",".join("%d:%s" % (s["index"], s["state"]) for s in states),
           ",".join(excluded_sources(evaluations)) or "none"))
    return evaluations
