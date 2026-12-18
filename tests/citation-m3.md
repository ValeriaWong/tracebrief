# Citation metrics M3 (2026-12-18)

Re-measured with `tests/citation_metrics.py --include-direct-answer`
on `traces/m3-live-run`, same definitions as
`tests/citation-baseline.md` (ALCE-style recall/precision,
FActScore-style atomic support). Full judgements:
`tests/citation-m3.json`.

| Claim set | Claims | Citation recall | Citation precision | Atomic support |
|---|---|---|---|---|
| Key findings | 16 | 1.000 (16/16) | 1.000 (16/16) | 1.000 (51/51) |
| Direct answer | 4 | 1.000 (4/4) | 1.000 (4/4) | 1.000 (12/12) |
| Combined | 20 | 1.000 (20/20) | 1.000 (20/20) | 1.000 (63/63) |

Baseline for comparison: b4-real-run recall 1.000 / precision 1.000 /
atomic 0.962; b5-demo-run recall 0.920 / precision 1.000 / atomic
0.933. The judge is conservative and literal (see baseline manual
spot-check), so these are lower-bound numbers and the comparison is
relative. The direct-answer sentences stayed close to their cited
findings by construction (one citation per sentence, verifier-gated),
which is why they score at the ceiling here; a direct answer that
synthesises more aggressively across findings would be the harder
test.

Judge: Groq gpt-oss-120b primary with Gemini 3.5-flash-lite fallback
(both used), 13 batched calls, 17,217 tokens, offline. Reproduce:

    python3 tests/citation_metrics.py traces/m3-live-run \
        --include-direct-answer --json-out tests/citation-m3.json
