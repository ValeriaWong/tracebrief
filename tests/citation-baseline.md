# Citation metrics baseline (M2 step 0, 2026-12-18)

Back-computed with `tests/citation_metrics.py` on the two committed
live traces. Definitions are in that file's header (ALCE-style
recall/precision adapted to one citation per finding; FActScore-style
atomic support rate against the cited excerpt). Full per-item
judgements: `tests/citation-baseline.json`.

| Trace | Findings | Citation recall | Recall (partial incl.) | Citation precision | FActScore-style | Atomic facts |
|---|---|---|---|---|---|---|
| traces/b4-real-run | 28 | 1.000 (28/28) | 1.000 | 1.000 (28/28) | 0.962 | 75/78 supported |
| traces/b5-demo-run | 25 | 0.920 (23/25) | 1.000 | 1.000 (25/25) | 0.933 | 70/75 supported |

Judge: Groq gpt-oss-120b primary with Gemini 3.5-flash-lite fallback
(both were used), 32 batched calls, 38,902 tokens total, offline
(not charged to any run budget). Reproduce:

    python3 tests/citation_metrics.py traces/b4-real-run traces/b5-demo-run \
        --json-out tests/citation-baseline.json

## Manual spot-check (5 judgements, checked 2026-12-18)

1. b4 paper-02:E2, atomic "BERT pushes the GLUE score to 80.5%"
   judged **unsupported** — wrong. The excerpt literally says
   "pushing the GLUE score to 80.5%". Judge false negative.
2. b4 video-01:E1, two atomic facts ("scores each query-key pair
   against the others", "takes a weighted sum of the values")
   judged **unsupported** — overly literal. The excerpt says "The
   model scores each word against the others and takes a weighted
   sum", which supports both in paraphrase. Judge false negatives.
3. b5 paper-03:E2 judged **partial**, and its atomic facts "without
   any gradient updates" / "without fine-tuning" judged
   **unsupported** — correct. The statement adds those qualifiers;
   the excerpt does not contain them. This is exactly the kind of
   over-claim the metric exists to catch.
4. b5 paper-02:E4 judged **partial** with three atomic facts
   **unsupported** — partial is defensible (the excerpt fragment
   never names BERT as the subject), but the atomic unsupported
   calls are harsh: the numbers 93.2 / 83.1 and both improvements
   are verbatim in the excerpt.
5. Entailed samples (b4 paper-01:E1/E2, b5 paper-01:E1/E2) —
   correct; statements are near-verbatim excerpts.

## Reading of the baseline

The judge is conservative and literal: of the 8 non-supported atomic
judgements across both traces, at least 5 are false negatives on
manual check, and 2 (b5 paper-03:E2) are true catches. So these
numbers are a lower bound on citation quality, and their value is
relative: re-measure later milestones with the same harness and
judge setup, and compare. High recall/precision is expected here —
findings are extracted with verbatim excerpts and statements stay
close to them; the metric will bite harder on synthesized direct
answers (M3), which is what it is for.
