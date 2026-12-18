# Risk-coverage measurement (M6 exploration B, 2026-12-18)

Dataset: 40 claim families from b4/b5/m2/m3 traces, each an original finding plus a deterministically corrupted twin (direction-swap 10, entity-swap 9, negation 9, negation-removal 1, number-shift 2, unsupported-qualifier 9); 80 items total. Family-level split: half calibration, half held-out. Labels: citation_metrics entailment judge (entailed = supported; partial counts as unsupported). Supported 38, unsupported 42 (partial 16).

## Evidence-conditioned confidence (primary)

- AUC all 0.951, calibration 0.950, held-out 0.955; ECE 0.060
- Answer-all: coverage 1.000, selective risk 0.525
- Calibration threshold for risk <= 0.05: 1.000 (calibration coverage 0.500, risk 0.050); held-out at that threshold: coverage 0.500, risk 0.100 (20 answered)
- Bins (lo-hi: n, mean confidence, support rate): 0.00-0.50: 39, 0.000, 0.026; 0.50-0.70: 0, n/a, n/a; 0.70-0.85: 1, 0.800, 0.000; 0.85-0.95: 0, n/a, n/a; 0.95-1.00: 40, 1.000, 0.925

## Claim-only confidence (secondary)

- AUC all 0.928, calibration 0.932, held-out 0.933; ECE 0.084
- Answer-all: coverage 1.000, selective risk 0.525
- No calibration threshold answers anything at selective risk <= 0.05.
- Bins (lo-hi: n, mean confidence, support rate): 0.00-0.50: 35, 0.034, 0.057; 0.50-0.70: 2, 0.500, 0.000; 0.70-0.85: 3, 0.800, 0.667; 0.85-0.95: 10, 0.900, 0.700; 0.95-1.00: 30, 0.983, 0.900

Judge/confidence models this run: none (cache), 0 calls, 0 tokens, offline. Labels/confidences may be reused from traces/m6-risk-cache.json on reruns, so call/token counts are per-run, not cumulative.
