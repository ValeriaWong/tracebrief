# Conflict held-out results (M3, 2026-12-18)

Production Likert judge (synthesizer.judge_conflict_pairs) over tests/conflict-heldout.json: 16 self-written paraphrase pairs (8 expected conflict, 8 expected agree), none from the Trap Pack. Confirmed = Likert > 8; possible = 6-8 (not counted as confirmed); below 6 = no conflict.

- Detection: 8/8 expected conflicts confirmed.
- False alarms: 0/8 expected-agree pairs confirmed.
- Possible band (6-8): 0 pair(s).
- Candidate generation offered 14/16 pairs to the judge (checked per pair in isolation).
- Judge calls: 2, tokens: 4980 (offline, not charged to a run budget).

| Pair | Expected | Likert | Band | Point |
|---|---|---|---|---|
| agree-complexity-paraphrase | agree | <6 | none |  |
| agree-numeric-paraphrase | agree | <6 | none |  |
| agree-rag-mechanism | agree | <6 | none |  |
| agree-finetuning-mechanism | agree | <6 | none |  |
| agree-latency-paraphrase | agree | <6 | none |  |
| agree-sparse-memory | agree | <6 | none |  |
| agree-emergence-metric | agree | <6 | none |  |
| agree-quantization-small-loss | agree | <6 | none |  |
| conflict-complexity-class | conflict | 10 | confirmed | "grows with the square of the sequence length" vs "linear in the sequence length, O(N)" |
| conflict-numeric-accuracy | conflict | 10 | confirmed | "92% accuracy" vs "84% accuracy" |
| conflict-rag-vs-finetuning | conflict | 10 | confirmed | "retrieval‑augmented generation outperforms fine‑tuning" vs "fine‑tuning outperforms retrieval‑augmented generation" |
| conflict-emergence-cause | conflict | 10 | confirmed | "Emergent abilities are a fundamental property of scaling" vs "Apparent emergent abilities are an artifact of metric choice" |
| conflict-quantization-loss | conflict | 10 | confirmed | "causes no accuracy loss" vs "drops benchmark accuracy by five points" |
| conflict-context-scope | conflict | 9 | confirmed | "always improve retrieval quality, at every length tested" vs "Beyond 32k tokens, longer context windows degrade retrieval quality" |
| conflict-cot-benefit | conflict | 10 | confirmed | "substantially improves multi‑step arithmetic accuracy" vs "gives no benefit on multi‑step arithmetic and slightly harms accuracy" |
| conflict-dropout-direction | conflict | 10 | confirmed | "Dropout reduces overfitting and improves validation accuracy" vs "Dropout increases overfitting and lowers validation accuracy" |

Scores below 6 are recorded as <6: the production judge returns records only for the possible and confirmed bands, and the exact low score does not change any brief.
