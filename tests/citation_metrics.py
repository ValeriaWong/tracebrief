#!/usr/bin/env python3
"""Offline citation-quality metrics for a finished TraceBrief run.

M2 yardstick (docs/research-notes-202612.md shortlist item 4). Two
metric families, reimplemented as batched LLM judgements. Same-named
metrics differ across papers, so the definitions used here are stated
exactly:

ALCE-style (Gao et al. 2023, arXiv:2305.14627), adapted to TraceBrief's
one-citation-per-finding briefs:
- citation recall = share of findings whose cited excerpt, on its own,
  entails the finding statement (judge answers entailed / partial /
  not_entailed; only "entailed" counts). ALCE concatenates all passages
  cited for a statement; TraceBrief findings carry exactly one citation,
  so the concatenation is that single excerpt.
- citation precision = share of citations that are not irrelevant to
  their statement (judge answers relevant / irrelevant). ALCE defines an
  irrelevant citation as one that neither supports the statement alone
  nor is needed given the others; with one citation per finding this
  reduces to: the excerpt is about the statement's claim at all.

FActScore-style (Min et al. 2023, arXiv:2305.14251):
- Each finding statement is decomposed into atomic facts (one
  information point each), each atomic fact is judged supported /
  unsupported against the finding's cited excerpt, and the score is
  supported / total atomic facts. FActScore measures precision only;
  it says nothing about coverage. The knowledge source here is the
  cited excerpt set, not Wikipedia.

Judge: batched calls through the connector helpers (tests/live_harness
HelperClients, Groq gpt-oss-120b primary, Gemini 3.5-flash-lite
backup). This is offline evaluation: calls do not count against any
run budget. Judgements are dumped to JSON so a human can spot-check
them; the numbers are only as good as the judge, which is why the
baseline file records a manual spot-check.

Usage (from the repo root):
    python3 tests/citation_metrics.py traces/b4-real-run traces/b5-demo-run \
        --json-out tests/citation-baseline.json
"""

import argparse
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from live_harness import make_clients  # noqa: E402
from tracebrief.models import complete_with_fallback  # noqa: E402

ENTAIL_BATCH = 7
DECOMPOSE_BATCH = 7
SUPPORT_BATCH = 10
JUDGE_MAX_TOKENS = 8192


def _parse_json_list(text):
    """Extract the first JSON list from model text. Raises ValueError."""
    start = text.find("[")
    end = text.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("no JSON list in judge reply: %r" % text[:200])
    data = json.loads(text[start:end + 1])
    if not isinstance(data, list):
        raise ValueError("judge reply is not a list")
    return data


class Judge:
    """Batched judge calls with accounting (calls, tokens, models used)."""

    def __init__(self):
        self.primary, self.backup = make_clients()
        self.calls = 0
        self.tokens = 0
        self.models = []

    def ask(self, prompt):
        result, client_name, _notes = complete_with_fallback(
            self.primary, self.backup, prompt,
            max_tokens=JUDGE_MAX_TOKENS)
        self.calls += 1
        self.tokens += (result.get("prompt_tokens", 0)
                        + result.get("completion_tokens", 0))
        if client_name not in self.models:
            self.models.append(client_name)
        return _parse_json_list(result["text"])


def load_findings(trace_dir, include_direct_answer=False):
    with open(os.path.join(trace_dir, "brief.json"),
              encoding="utf-8") as fh:
        brief = json.load(fh)
    findings = [dict(f, claim_type="key_finding")
                for f in brief.get("key_findings") or []]
    if include_direct_answer:
        # M3: direct-answer sentences are synthesized claims, exactly
        # where citation quality can slip; score them with the same
        # definitions. Baseline traces have no direct answer, so
        # their numbers are unchanged either way.
        for sentence in (brief.get("direct_answer") or {}).get(
                "sentences") or []:
            findings.append({
                "statement": sentence.get("text", ""),
                "citation": sentence.get("citation"),
                "excerpt": sentence.get("excerpt", ""),
                "claim_type": "direct_answer",
            })
    return brief, findings


def judge_entailment(judge, findings):
    """Per finding: entailed/partial/not_entailed + relevant/irrelevant."""
    judgements = []
    for i in range(0, len(findings), ENTAIL_BATCH):
        batch = findings[i:i + ENTAIL_BATCH]
        items = "\n\n".join(
            "ITEM %d\nSTATEMENT: %s\nCITED EXCERPT: %s"
            % (j, f["statement"], f["excerpt"])
            for j, f in enumerate(batch))
        prompt = (
            "You are judging citation quality. For each item, decide:\n"
            "1. entailment: does the CITED EXCERPT on its own entail the "
            "STATEMENT (a reader who trusts the excerpt must accept the "
            "statement)? Answer \"entailed\", \"partial\" (excerpt "
            "supports part of the statement or a weaker version), or "
            "\"not_entailed\".\n"
            "2. relevance: is the excerpt about the statement's claim at "
            "all? Answer \"relevant\" or \"irrelevant\".\n"
            "Judge only from the excerpt text given; do not use outside "
            "knowledge. Reply with ONLY a JSON list, one object per "
            "item in order: [{\"item\": 0, \"entailment\": \"entailed\", "
            "\"relevance\": \"relevant\"}, ...]\n\n" + items)
        rows = judge.ask(prompt)
        by_item = {r.get("item"): r for r in rows if isinstance(r, dict)}
        for j, f in enumerate(batch):
            row = by_item.get(j) or {}
            judgements.append({
                "citation": f.get("citation"),
                "claim_type": f.get("claim_type", "key_finding"),
                "statement": f["statement"],
                "excerpt": f["excerpt"],
                "entailment": row.get("entailment") or "missing",
                "relevance": row.get("relevance") or "missing",
            })
    return judgements


def judge_atomic(judge, findings):
    """Decompose statements into atomic facts, judge support per fact."""
    decomposed = []  # (finding_index, [atomic facts])
    for i in range(0, len(findings), DECOMPOSE_BATCH):
        batch = findings[i:i + DECOMPOSE_BATCH]
        items = "\n".join("ITEM %d: %s" % (j, f["statement"])
                          for j, f in enumerate(batch))
        prompt = (
            "Decompose each statement into atomic facts: short claims "
            "that each carry exactly one information point, keeping "
            "names, numbers and qualifiers. Reply with ONLY a JSON "
            "list, one object per item in order: [{\"item\": 0, "
            "\"facts\": [\"...\", \"...\"]}, ...]\n\n" + items)
        rows = judge.ask(prompt)
        by_item = {r.get("item"): r for r in rows if isinstance(r, dict)}
        for j, _f in enumerate(batch):
            facts = (by_item.get(j) or {}).get("facts") or []
            facts = [str(x) for x in facts if str(x).strip()]
            decomposed.append((i + j, facts))

    flat = []  # (finding_index, fact)
    for idx, facts in decomposed:
        for fact in facts:
            flat.append((idx, fact))
    judgements = []
    for i in range(0, len(flat), SUPPORT_BATCH):
        batch = flat[i:i + SUPPORT_BATCH]
        items = "\n\n".join(
            "ITEM %d\nATOMIC FACT: %s\nCITED EXCERPT: %s"
            % (j, fact, findings[idx]["excerpt"])
            for j, (idx, fact) in enumerate(batch))
        prompt = (
            "For each item, decide whether the CITED EXCERPT supports "
            "the ATOMIC FACT (the excerpt states it or directly implies "
            "it). Answer \"supported\" or \"unsupported\". Judge only "
            "from the excerpt text; do not use outside knowledge. "
            "Reply with ONLY a JSON list, one object per item in order: "
            "[{\"item\": 0, \"support\": \"supported\"}, ...]\n\n" + items)
        rows = judge.ask(prompt)
        by_item = {r.get("item"): r for r in rows if isinstance(r, dict)}
        for j, (idx, fact) in enumerate(batch):
            row = by_item.get(j) or {}
            judgements.append({
                "citation": findings[idx].get("citation"),
                "claim_type": findings[idx].get("claim_type",
                                               "key_finding"),
                "statement": findings[idx]["statement"],
                "atomic_fact": fact,
                "excerpt": findings[idx]["excerpt"],
                "support": row.get("support") or "missing",
            })
    return judgements


def score_trace(trace_dir, judge, include_direct_answer=False):
    brief, findings = load_findings(
        trace_dir, include_direct_answer=include_direct_answer)
    entail = judge_entailment(judge, findings)
    atomic = judge_atomic(judge, findings)
    n = len(findings)
    entailed = sum(1 for j in entail if j["entailment"] == "entailed")
    partial = sum(1 for j in entail if j["entailment"] == "partial")
    relevant = sum(1 for j in entail if j["relevance"] == "relevant")
    supported = sum(1 for j in atomic if j["support"] == "supported")
    return {
        "trace_dir": trace_dir,
        "topic": brief.get("topic"),
        "findings": n,
        "direct_answer_findings": sum(
            1 for f in findings
            if f.get("claim_type") == "direct_answer"),
        "citation_recall": (entailed / n) if n else None,
        "citation_recall_partial_inclusive":
            ((entailed + partial) / n) if n else None,
        "citation_precision": (relevant / n) if n else None,
        "entailed": entailed,
        "partial": partial,
        "relevant": relevant,
        "atomic_facts": len(atomic),
        "atomic_supported": supported,
        "factscore": (supported / len(atomic)) if atomic else None,
        "entailment_judgements": entail,
        "atomic_judgements": atomic,
    }


def main():
    parser = argparse.ArgumentParser(description="Citation metrics")
    parser.add_argument("trace_dirs", nargs="+")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--include-direct-answer", action="store_true",
                        help="also score M3 direct-answer sentences")
    args = parser.parse_args()

    judge = Judge()
    results = []
    for trace_dir in args.trace_dirs:
        result = score_trace(
            trace_dir, judge,
            include_direct_answer=args.include_direct_answer)
        results.append(result)
        print("%s: findings=%d recall=%.3f (partial-inclusive %.3f) "
              "precision=%.3f factscore=%.3f (%d/%d atomic)"
              % (trace_dir, result["findings"],
                 result["citation_recall"] or 0,
                 result["citation_recall_partial_inclusive"] or 0,
                 result["citation_precision"] or 0,
                 result["factscore"] or 0,
                 result["atomic_supported"], result["atomic_facts"]),
              flush=True)
    print("judge: models=%s calls=%d tokens=%d"
          % (",".join(judge.models), judge.calls, judge.tokens))
    if args.json_out:
        payload = {
            "judge_models": judge.models,
            "judge_calls": judge.calls,
            "judge_tokens": judge.tokens,
            "results": results,
        }
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        print("wrote %s" % args.json_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
