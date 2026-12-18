"""Planner (plan.md section 3; prompts.md section 2).

B1: deterministic, model-free planning from a fixed three-question
template (make_plan). That template is still the mock / no-key path and
the fallback whenever model planning fails: a run must never die
because the planner could not parse a model reply.

M2 (docs/research-notes-202612.md shortlist item 1, STORM-style
perspective-guided question asking): in live mode make_plan_v2 makes
two model calls — one proposes 3-4 perspectives on the topic (always
including a basic-facts perspective), one generates 3-6 sub-questions
across those perspectives, each with a perspective label, a one-line
reason, and 1-2 academic search queries for corrective source-adding
(crag.py). Decisions and any fallback reason go to the trace.

Plan contract (unchanged keys plus additions):
- sub_questions: list[str] (synthesizer/render consume this)
- sub_question_details: [{question, perspective, reason,
  search_queries}] (empty in template mode)
- perspectives: [{name, focus}] (empty in template mode)
- order, token_split, skip: as B1
- planner: which planner produced the plan
- planner_fallback_reason: present only when v2 fell back
"""

import json

from tracebrief.models import RateLimited, complete_with_fallback

TOKEN_SPLIT = {"fetch": 0.20, "extract": 0.40, "synthesize": 0.25, "verify": 0.15}

PLANNER_MAX_TOKENS = 4096
MIN_SUB_QUESTIONS = 3
MAX_SUB_QUESTIONS = 6


def _token_split(max_tokens):
    token_split = {k: int(max_tokens * v) for k, v in TOKEN_SPLIT.items()}
    # Rounding must not exceed the budget: trim the largest share.
    overflow = sum(token_split.values()) - max_tokens
    if overflow > 0:
        token_split["extract"] -= overflow
    return token_split


def make_plan(run_input):
    """Deterministic template planner (B1). Mock mode and fallback."""
    topic = run_input.get("topic", "")
    sources = run_input.get("sources", [])
    budget = run_input.get("budget", {})
    max_tokens = budget.get("max_tokens", 120000)

    sub_questions = [
        "What does the fetched evidence say about: %s" % topic,
        "Which methods or mechanisms are reported across the sources?",
        "Where do the sources disagree, and what is left unresolved?",
    ]
    order = [s.get("source_id") for s in sources]
    return {
        "sub_questions": sub_questions,
        "sub_question_details": [],
        "perspectives": [],
        "order": order,
        "token_split": _token_split(max_tokens),
        "skip": [],
        "planner": "mock-template-v0 (B1: deterministic; model-based planner in B2/B3)",
    }


def _parse_json_object(text):
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in planner reply")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("planner reply is not a JSON object")
    return data


def _validate_perspectives(data):
    raw = data.get("perspectives")
    if not isinstance(raw, list) or not (3 <= len(raw) <= 4):
        raise ValueError("perspectives must be a list of 3-4 items")
    perspectives = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("perspective is not an object")
        name = str(item.get("name") or "").strip()
        focus = str(item.get("focus") or "").strip()
        if not name:
            raise ValueError("perspective without a name")
        perspectives.append({"name": name, "focus": focus})
    return perspectives


def _validate_sub_questions(data, perspectives, topic):
    raw = data.get("sub_questions")
    if not isinstance(raw, list):
        raise ValueError("sub_questions must be a list")
    names = {p["name"] for p in perspectives}
    details = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        if not question or question.lower() in seen:
            continue
        seen.add(question.lower())
        perspective = str(item.get("perspective") or "").strip()
        if perspective not in names:
            perspective = perspectives[0]["name"]
        queries = item.get("search_queries") or []
        queries = [str(q).strip() for q in queries if str(q).strip()][:2]
        if not queries:
            queries = [topic]
        details.append({
            "question": question,
            "perspective": perspective,
            "reason": str(item.get("reason") or "").strip(),
            "search_queries": queries,
        })
        if len(details) >= MAX_SUB_QUESTIONS:
            break
    if len(details) < MIN_SUB_QUESTIONS:
        raise ValueError("only %d usable sub-questions (need %d+)"
                         % (len(details), MIN_SUB_QUESTIONS))
    return details


def _planner_call(primary, backup, budget, kill, trace, tool, prompt):
    kill.check(tool)
    budget.check(tool)
    budget.spend_call()
    result, client_name, notes = complete_with_fallback(
        primary, backup, prompt, max_tokens=PLANNER_MAX_TOKENS)
    tokens = (result.get("prompt_tokens", 0)
              + result.get("completion_tokens", 0))
    budget.spend_tokens(tokens)
    trace.log_call(tool, {"prompt_chars": len(prompt)},
                   {"client": client_name, "fallback_notes": notes},
                   tokens=tokens)
    return result["text"]


def make_plan_v2(run_input, primary, backup, budget, kill, trace,
                 mock=False):
    """Model-driven planner with template fallback (M2).

    Mock mode and missing/mock clients return the template plan
    unchanged. Any model or parse failure also returns the template
    plan, with planner_fallback_reason recorded — planning must never
    kill a run. BudgetExceeded and KillRequested propagate: those are
    run-level stops, not planner failures.
    """
    if mock or primary is None or primary.name == "mock":
        return make_plan(run_input)
    topic = run_input.get("topic", "")
    seed_refs = [s.get("ref", "") for s in run_input.get("sources", [])]
    try:
        perspectives_text = _planner_call(
            primary, backup, budget, kill, trace, "plan_perspectives",
            "You are planning a literature research brief.\n"
            "TOPIC: %s\n"
            "Seed sources already chosen (refs only): %s\n\n"
            "Propose 3-4 distinct perspectives from which to research "
            "this topic. One perspective must cover basic facts and "
            "definitions; the others should cover genuinely different "
            "angles (for example mechanisms, evidence and benchmarks, "
            "failure modes, costs and trade-offs, open problems — "
            "choose what fits the topic). Reply with ONLY a JSON "
            "object: {\"perspectives\": [{\"name\": \"...\", "
            "\"focus\": \"one line on what this perspective looks "
            "for\"}, ...]}" % (topic, ", ".join(seed_refs) or "none"))
        perspectives = _validate_perspectives(
            _parse_json_object(perspectives_text))

        perspective_lines = "\n".join(
            "- %s: %s" % (p["name"], p["focus"]) for p in perspectives)
        questions_text = _planner_call(
            primary, backup, budget, kill, trace, "plan_subquestions",
            "You are planning a literature research brief.\n"
            "TOPIC: %s\n"
            "PERSPECTIVES:\n%s\n\n"
            "Generate %d-%d concrete sub-questions that together cover "
            "the perspectives. Each sub-question must be answerable "
            "from academic papers, specific to this topic (no generic "
            "template questions), and come with 1-2 academic search "
            "queries (short keyword phrases suitable for arXiv / "
            "Semantic Scholar search) that would find papers answering "
            "it. Reply with ONLY a JSON object: {\"sub_questions\": "
            "[{\"question\": \"...\", \"perspective\": \"<one of the "
            "perspective names above>\", \"reason\": \"one line\", "
            "\"search_queries\": [\"...\", \"...\"]}, ...]}"
            % (topic, perspective_lines,
               MIN_SUB_QUESTIONS, MAX_SUB_QUESTIONS))
        details = _validate_sub_questions(
            _parse_json_object(questions_text), perspectives, topic)
    except (RateLimited, ValueError) as exc:
        plan = make_plan(run_input)
        plan["planner_fallback_reason"] = str(exc)
        trace.log_ledger("planner_fallback",
                         "model planner failed, template used: %s" % exc)
        return plan

    budget_dict = run_input.get("budget", {})
    plan = {
        "sub_questions": [d["question"] for d in details],
        "sub_question_details": details,
        "perspectives": perspectives,
        "order": [s.get("source_id") for s in run_input.get("sources", [])],
        "token_split": _token_split(budget_dict.get("max_tokens", 120000)),
        "skip": [],
        "planner": "storm-v2 (perspective-guided, model-generated)",
    }
    trace.log_ledger(
        "planner_v2",
        "perspectives=%s sub_questions=%d"
        % (", ".join(p["name"] for p in perspectives), len(details)))
    return plan
