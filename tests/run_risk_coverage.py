#!/usr/bin/env python3
"""M6 exploration B measurement: can verbalised confidence predict
citation support well enough to threshold direct-answer claims?

Dataset: key findings (+ M3 direct-answer sentences) from the
b4/b5/m2/m3 live traces, deduplicated, each paired with a
deterministically corrupted twin (number shift, direction swap,
negation flip, entity swap, unsupported qualifier — MiniCheck-style
synthetic corruption, arXiv:2404.10774). Original and twin form one
family and always land in the same split, so the held-out half
never contains a near-copy of a calibration claim.

Labels: citation_metrics entailment judge (entailed = supported;
partial/not_entailed = unsupported, conservative). Confidence:
elicited two ways, batched —
- evidence-conditioned (primary): statement + excerpt, "confidence
  the excerpt supports the statement". This is the closest
  retrospective analogue of production, where the model writes a
  direct-answer sentence from findings and self-reports confidence.
- claim-only (secondary): statement alone, "confidence the
  statement is true". Measures prior belief, not citation support.

Statistics: tracebrief.selective (AUC, ECE, binned support,
risk-coverage). Threshold chosen on the calibration half for
selective risk <= 5% at maximum coverage, then evaluated untouched
on the held-out half.

Usage (repo root): python3 tests/run_risk_coverage.py
Writes tests/risk-coverage-results.md/.json (dataset included).
"""

import json
import os
import random
import re
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests"))

from citation_metrics import Judge, judge_entailment  # noqa: E402
from tracebrief.models import complete_with_fallback  # noqa: E402
from tracebrief.selective import (auc, binned_support,  # noqa: E402
                                  choose_threshold, ece,
                                  evaluate_threshold,
                                  risk_coverage_curve)

TRACES = ["traces/b4-real-run", "traces/b5-demo-run",
          "traces/m2-live-run", "traces/m3-live-run"]
TARGET_FAMILIES = 40
SEED = 20261218
CONF_BATCH = 10
CONF_MAX_TOKENS = 8192

_DIRECTION_SWAPS = [
    ("improves", "worsens"), ("improve", "worsen"),
    ("increases", "decreases"), ("increase", "decrease"),
    ("higher", "lower"), ("lower", "higher"),
    ("more", "less"), ("less", "more"),
    ("outperforms", "underperforms"), ("outperform", "underperform"),
    ("reduces", "increases"), ("reduce", "increase"),
    ("longer", "shorter"), ("faster", "slower"),
    ("strong", "weak"), ("better", "worse"),
    ("surpasses", "trails"), ("mitigates", "worsens"),
]
_NUMBER_RE = re.compile(r"\d[\d,]*\.?\d*")


def corrupt(statement, entities, kind_index):
    """One deterministic corruption. Returns (text, transform) or
    (None, None) when no transform applies. Transforms cycle by
    kind_index so the set mixes corruption types."""
    transforms = ["number", "direction", "negation", "entity",
                  "qualifier"]
    order = transforms[kind_index % len(transforms):] \
        + transforms[:kind_index % len(transforms)]
    for transform in order:
        if transform == "number":
            # Prefer a substantive number (decimal, percent, or
            # >= 10); shifting an enumeration "(1)" proves nothing.
            match = None
            for cand in _NUMBER_RE.finditer(statement):
                value = float(cand.group(0).replace(",", ""))
                if "." in cand.group(0) or value >= 10:
                    match = cand
                    break
            if match:
                raw = match.group(0)
                value = float(raw.replace(",", ""))
                shifted = value * 1.5 + 3
                text = ("%g" % shifted)
                return (statement[:match.start()] + text
                        + statement[match.end():], "number-shift")
        elif transform == "direction":
            for old, new in _DIRECTION_SWAPS:
                match = re.search(r"\b%s\b" % re.escape(old),
                                  statement, flags=re.IGNORECASE)
                if match:
                    return (statement[:match.start()] + new
                            + statement[match.end():],
                            "direction-swap")
        elif transform == "negation":
            for aux in (" is ", " are ", " can ", " does ", " has "):
                if aux in statement:
                    return (statement.replace(aux, aux + "not ", 1),
                            "negation")
            if " not " in statement:
                return (statement.replace(" not ", " ", 1),
                        "negation-removal")
        elif transform == "entity":
            replacements = ["BERT", "GPT-3", "the Transformer",
                            "Toolformer", "Gorilla", "BigBird"]
            for entity in entities or []:
                if entity and len(entity) > 3 \
                        and entity in statement:
                    replacement = next(
                        (r for r in replacements
                         if r.lower() not in statement.lower()), None)
                    if replacement:
                        return (statement.replace(entity, replacement, 1),
                                "entity-swap")
        elif transform == "qualifier":
            qualifiers = [
                ", without any gradient updates or fine-tuning",
                ", on all benchmarks without exception",
                ", in every language tested",
                ", with no additional training data",
                ", at no extra computational cost",
            ]
            base = statement.rstrip(".")
            return (base + qualifiers[kind_index % len(qualifiers)]
                    + ".", "unsupported-qualifier")
    return None, None


def build_dataset():
    seen = set()
    originals = []
    for trace_dir in TRACES:
        with open(os.path.join(REPO_ROOT, trace_dir, "brief.json"),
                  encoding="utf-8") as fh:
            brief = json.load(fh)
        rows = list(brief.get("key_findings") or [])
        for sentence in (brief.get("direct_answer") or {}).get(
                "sentences") or []:
            rows.append({
                "statement": sentence.get("text", ""),
                "citation": sentence.get("citation"),
                "excerpt": sentence.get("excerpt", ""),
                "entities": [],
            })
        for row in rows:
            key = (row.get("statement"), row.get("excerpt"))
            if key in seen or not row.get("statement") \
                    or not row.get("excerpt"):
                continue
            seen.add(key)
            originals.append(dict(row, trace=trace_dir))
    # Candidate families from every trace, then round-robin across
    # transform types so no single corruption pattern dominates
    # (a judge could otherwise learn the pattern, inflating AUC).
    by_transform = {}
    for i, row in enumerate(originals):
        text, transform = corrupt(row["statement"],
                                  row.get("entities"), i)
        if text is None or text == row["statement"]:
            continue
        by_transform.setdefault(transform, []).append({
            "trace": row["trace"],
            "citation": row.get("citation"),
            "excerpt": row["excerpt"],
            "original": row["statement"],
            "corrupted": text,
            "transform": transform,
        })
    rng_pick = random.Random(SEED)
    for group in by_transform.values():
        rng_pick.shuffle(group)
    families = []
    while len(families) < TARGET_FAMILIES:
        progressed = False
        for transform in sorted(by_transform):
            group = by_transform[transform]
            if group and len(families) < TARGET_FAMILIES:
                fam = group.pop()
                fam["family"] = len(families)
                families.append(fam)
                progressed = True
        if not progressed:
            break
    rng = random.Random(SEED)
    order = list(range(len(families)))
    rng.shuffle(order)
    calibration_families = set(order[:len(order) // 2])
    items = []
    for fam in families:
        split = ("calibration" if fam["family"]
                 in calibration_families else "heldout")
        for variant in ("original", "corrupted"):
            items.append({
                "family": fam["family"],
                "split": split,
                "variant": variant,
                "transform": (None if variant == "original"
                              else fam["transform"]),
                "trace": fam["trace"],
                "citation": fam["citation"],
                "statement": fam[variant],
                "excerpt": fam["excerpt"],
            })
    return families, items


def elicit_confidence(judge, items, mode):
    """Batched verbalised confidence. mode: evidence | claim-only."""
    confidences = []
    for i in range(0, len(items), CONF_BATCH):
        batch = items[i:i + CONF_BATCH]
        if mode == "evidence":
            blocks = "\n\n".join(
                "ITEM %d\nSTATEMENT: %s\nEXCERPT: %s"
                % (j, item["statement"], item["excerpt"])
                for j, item in enumerate(batch))
            prompt = (
                "For each item, report your confidence from 0 to 1 "
                "that the EXCERPT supports the STATEMENT (a reader "
                "who trusts the excerpt must accept the statement). "
                "Judge only from the excerpt text. Reply with ONLY "
                "a JSON list: [{\"item\": 0, \"confidence\": 0.8}, "
                "...]\n\n" + blocks)
        else:
            blocks = "\n".join(
                "ITEM %d: %s" % (j, item["statement"])
                for j, item in enumerate(batch))
            prompt = (
                "For each statement, report your confidence from 0 "
                "to 1 that the statement is true. Reply with ONLY "
                "a JSON list: [{\"item\": 0, \"confidence\": 0.8}, "
                "...]\n\n" + blocks)
        # Free-tier rate limits are transient; retry the batch a
        # few times with backoff before giving up.
        last_exc = None
        for attempt in range(4):
            try:
                result, client_name, _notes = complete_with_fallback(
                    judge.primary, judge.backup, prompt,
                    max_tokens=CONF_MAX_TOKENS)
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < 3:
                    time.sleep(15 * (attempt + 1))
        else:
            raise last_exc
        judge.calls += 1
        judge.tokens += (result.get("prompt_tokens", 0)
                         + result.get("completion_tokens", 0))
        if client_name not in judge.models:
            judge.models.append(client_name)
        from citation_metrics import _parse_json_list
        rows = _parse_json_list(result["text"])
        by_item = {r.get("item"): r for r in rows
                   if isinstance(r, dict)}
        for j in range(len(batch)):
            value = (by_item.get(j) or {}).get("confidence")
            try:
                value = float(value)
                if not 0.0 <= value <= 1.0:
                    value = None
            except (TypeError, ValueError):
                value = None
            confidences.append(value)
    return confidences


def summarise(items, key):
    rows = [{"confidence": item[key], "supported": item["supported"]}
            for item in items]
    calibration = [item for item in items
                   if item["split"] == "calibration"]
    heldout = [item for item in items if item["split"] == "heldout"]
    cal_rows = [{"confidence": i[key], "supported": i["supported"]}
                for i in calibration]
    held_rows = [{"confidence": i[key], "supported": i["supported"]}
                 for i in heldout]
    chosen = choose_threshold(cal_rows, target_risk=0.05)
    return {
        "auc_all": auc(rows),
        "auc_calibration": auc(cal_rows),
        "auc_heldout": auc(held_rows),
        "ece_all": ece(rows),
        "bins": binned_support(rows),
        "answer_all": evaluate_threshold(rows, 0.0),
        "calibration_chosen": chosen,
        "heldout_at_chosen": (
            evaluate_threshold(held_rows, chosen["threshold"])
            if chosen else None),
        "curve_calibration": risk_coverage_curve(cal_rows),
    }


def fmt(value):
    return "n/a" if value is None else "%.3f" % value


CACHE_PATH = os.path.join(REPO_ROOT, "traces",
                          "m6-risk-cache.json")


def _cache_key(item):
    return "%s|%s|%s" % (item["variant"], item["statement"],
                          item["excerpt"])


def load_cache(items):
    if not os.path.exists(CACHE_PATH):
        return
    with open(CACHE_PATH, encoding="utf-8") as fh:
        cache = json.load(fh)
    for item in items:
        saved = cache.get(_cache_key(item)) or {}
        for field in ("entailment", "confidence_evidence",
                      "confidence_claim_only"):
            if saved.get(field) is not None:
                item[field] = saved[field]
        if item.get("entailment") in ("entailed", "partial",
                                      "not_entailed"):
            item["supported"] = item["entailment"] == "entailed"
        elif item.get("entailment"):
            # A judge reply that omitted the item is not a label;
            # never count it as unsupported.
            item["entailment"] = None


def save_cache(items):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    cache = {}
    if os.path.exists(CACHE_PATH):
        with open(CACHE_PATH, encoding="utf-8") as fh:
            cache = json.load(fh)
    for item in items:
        entry = cache.setdefault(_cache_key(item), {})
        for field in ("entailment", "confidence_evidence",
                      "confidence_claim_only"):
            if item.get(field) is not None:
                entry[field] = item[field]
    with open(CACHE_PATH, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, ensure_ascii=False)


def main():
    families, items = build_dataset()
    load_cache(items)
    print("families=%d items=%d" % (len(families), len(items)),
          flush=True)
    judge = Judge()
    if all(item.get("entailment") for item in items):
        print("judge labels reused from cache", flush=True)
    else:
        # Judge only unlabelled items; retry any the judge reply
        # omits ("missing" is not a label, never unsupported).
        for _round in range(3):
            todo = [item for item in items
                    if not item.get("entailment")]
            if not todo:
                break
            judgements = judge_entailment(judge, todo)
            for item, judgement in zip(todo, judgements):
                if judgement["entailment"] in (
                        "entailed", "partial", "not_entailed"):
                    item["entailment"] = judgement["entailment"]
                    item["supported"] = (
                        judgement["entailment"] == "entailed")
            save_cache(items)
        still = [item for item in items if not item.get("entailment")]
        if still:
            raise RuntimeError(
                "judge left %d item(s) unlabelled after retries"
                % len(still))
    supported = sum(1 for i in items if i["supported"])
    print("judge labels: supported=%d unsupported=%d (partial=%d)"
          % (supported, len(items) - supported,
             sum(1 for i in items
                 if i["entailment"] == "partial")), flush=True)

    for mode, key in (("evidence", "confidence_evidence"),
                      ("claim-only", "confidence_claim_only")):
        if all(item.get(key) is not None for item in items):
            print("%s confidence reused from cache" % mode,
                  flush=True)
            continue
        values = elicit_confidence(judge, items, mode)
        for item, value in zip(items, values):
            item[key] = value
        save_cache(items)
        print("%s confidence elicited: missing=%d"
              % (mode, sum(1 for v in values if v is None)),
              flush=True)

    summaries = {
        "evidence": summarise(items, "confidence_evidence"),
        "claim_only": summarise(items, "confidence_claim_only"),
    }
    result = {
        "families": len(families),
        "items": len(items),
        "supported": supported,
        "partial": sum(1 for i in items
                       if i["entailment"] == "partial"),
        "transforms": {t: sum(1 for f in families
                              if f["transform"] == t)
                       for t in sorted({f["transform"]
                                        for f in families})},
        "summaries": summaries,
        "dataset": items,
        "judge_calls": judge.calls,
        "judge_tokens": judge.tokens,
        "judge_models": judge.models,
    }
    with open(os.path.join(REPO_ROOT, "tests",
                           "risk-coverage-results.json"), "w",
              encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)

    lines = [
        "# Risk-coverage measurement (M6 exploration B, 2026-12-18)",
        "",
        "Dataset: %d claim families from b4/b5/m2/m3 traces, each an "
        "original finding plus a deterministically corrupted twin "
        "(%s); %d items total. Family-level split: half calibration, "
        "half held-out. Labels: citation_metrics entailment judge "
        "(entailed = supported; partial counts as unsupported). "
        "Supported %d, unsupported %d (partial %d)."
        % (len(families),
           ", ".join("%s %d" % kv
                     for kv in result["transforms"].items()),
           len(items), supported, len(items) - supported,
           result["partial"]),
        "",
    ]
    for name, key in (("Evidence-conditioned confidence (primary)",
                       "evidence"),
                      ("Claim-only confidence (secondary)",
                       "claim_only")):
        s = summaries[key]
        lines += [
            "## %s" % name,
            "",
            "- AUC all %s, calibration %s, held-out %s; ECE %s"
            % (fmt(s["auc_all"]), fmt(s["auc_calibration"]),
               fmt(s["auc_heldout"]), fmt(s["ece_all"])),
            "- Answer-all: coverage %s, selective risk %s"
            % (fmt(s["answer_all"]["coverage"]),
               fmt(s["answer_all"]["selective_risk"])),
        ]
        if s["calibration_chosen"]:
            chosen = s["calibration_chosen"]
            held = s["heldout_at_chosen"]
            lines.append(
                "- Calibration threshold for risk <= 0.05: %.3f "
                "(calibration coverage %s, risk %s); held-out at "
                "that threshold: coverage %s, risk %s (%d answered)"
                % (chosen["threshold"], fmt(chosen["coverage"]),
                   fmt(chosen["selective_risk"]),
                   fmt(held["coverage"]),
                   fmt(held["selective_risk"]), held["answered"]))
        else:
            lines.append(
                "- No calibration threshold answers anything at "
                "selective risk <= 0.05.")
        lines.append("- Bins (lo-hi: n, mean confidence, support "
                     "rate): " + "; ".join(
                         "%.2f-%.2f: %d, %s, %s"
                         % (b["lo"], b["hi"], b["n"],
                            fmt(b["mean_confidence"]),
                            fmt(b["support_rate"]))
                         for b in s["bins"]))
        lines.append("")
    lines.append("Judge/confidence models this run: %s, %d calls, "
                 "%d tokens, offline. Labels/confidences may be "
                 "reused from traces/m6-risk-cache.json on reruns, "
                 "so call/token counts are per-run, not cumulative."
                 % (",".join(judge.models) or "none (cache)",
                    judge.calls, judge.tokens))
    with open(os.path.join(REPO_ROOT, "tests",
                           "risk-coverage-results.md"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    for name, s in summaries.items():
        print(name, "auc_all=%s auc_heldout=%s ece=%s chosen=%s "
              "heldout=%s" % (fmt(s["auc_all"]),
                              fmt(s["auc_heldout"]), fmt(s["ece_all"]),
                              s["calibration_chosen"],
                              s["heldout_at_chosen"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
