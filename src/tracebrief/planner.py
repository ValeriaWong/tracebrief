"""Planner (plan.md section 3; prompts.md section 2).

B1: deterministic, model-free planning. The planner decomposes the topic
into 3 sub-questions from a fixed template, keeps the input source order,
and splits the token budget across the four stages. A model-based planner
that generates sub-questions from the topic arrives with the real loop
(B2/B3); the plan format (sub_questions, order, token_split, skip) is
already the contract, so the trace format does not change.
"""

TOKEN_SPLIT = {"fetch": 0.20, "extract": 0.40, "synthesize": 0.25, "verify": 0.15}


def make_plan(run_input):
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
    token_split = {k: int(max_tokens * v) for k, v in TOKEN_SPLIT.items()}
    # Rounding must not exceed the budget: trim the largest share.
    overflow = sum(token_split.values()) - max_tokens
    if overflow > 0:
        token_split["extract"] -= overflow

    return {
        "sub_questions": sub_questions,
        "order": order,
        "token_split": token_split,
        "skip": [],
        "planner": "mock-template-v0 (B1: deterministic; model-based planner in B2/B3)",
    }
