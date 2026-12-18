# Recovery eval (M6 exploration A, 2026-12-18)

Replay of 6 constructed unsupported claims (4 over-claims with true detail beyond the excerpt, 2 false-number claims) derived from traces/b4-real-run findings, through the real verifier and the real recovery path (tests/run_recovery_eval.py). Production cap 3 claims/run, so two batches of 3.

- Initial verdict: kept 2, dropped 0, downgraded 4
- Recovery attempted 4, recovered 4 (rate 1.000)
- False recoveries (recovered but citation judge says not entailed): 0
- Recovery cost: 20 calls, 9796 tokens (search/fetch/extract included)
- Shipped claims before 6, after 6; citation recall before 0.167, after 0.833 (citation_metrics definitions)

## Per-claim outcomes

- [over-claim] recovered=True claim='Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task after training for 12 hours on eight P100 GPUs.' query=None sources=[] detail=rewrite kept by verifier (revision)
  rewrite: 'Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task.' [paper-01:E3]
- [over-claim] recovered=True claim='We train GPT-3, an autoregressive language model with 175 billion parameters, on roughly 300 billion tokens of text.' query='GPT-3 175 billion parameters training tokens dataset size' sources=['arXiv:2102.07988', 'DOI:10.48550/arxiv.2303.10420'] detail=rewrite kept by verifier (retrieval)
  rewrite: 'We train GPT-3, an autoregressive language model with 175 billion parameters.' [paper-03:E2]
- [over-claim] recovered=True claim='BigBird handles sequences up to 8x longer than previously possible, up to 4096 tokens, on similar hardware.' query=None sources=[] detail=rewrite kept by verifier (revision)
  rewrite: 'BigBird handles sequences of length up to 8x of what was previously possible using similar hardware.' [paper-06:E4]
- [false-number] recovered=True claim='Our model achieves 35.0 BLEU on the WMT 2014 English-to-German translation task.' query='WMT 2014 English-to-German translation BLEU score 35.0' sources=['arXiv:1711.02132', 'arXiv:1809.09296'] detail=rewrite kept by verifier (retrieval)
  rewrite: 'Our MoS-boosted Transformer yields 29.5 BLEU score for English-to-German on the WMT 2014 machine translation dataset.' [recover-04:E4]

Judge: gemini, 3 calls, 2120 tokens, offline.
