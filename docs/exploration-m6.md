# M6 exploration: claim recovery and risk-coverage thresholding

Date: 2026-12-18. Two candidates from `docs/research-notes-202612.md`
that M2-M4 did not cover, reproduced and measured against the same
definitions as the citation baseline (`tests/citation-baseline.md`).
Both ship behind default-off switches in this commit; verdicts below
say whether flipping the default is recommended.

Summary:

- A. RARR-style claim recovery: **adopt the mechanism, keep the
  switch off for now.** 4/4 attempted claims recovered in the final
  eval run, 0 false recoveries, citation recall 0.167 -> 0.833 on
  the constructed set. Most of the value came from revision
  (trimming to the original excerpt), not retrieval. Recommend one
  prospective live run with `TRACEBRIEF_RECOVER=1` before default-on.
- B. Risk-coverage thresholding on verbalised confidence: **do not
  adopt.** Confidence ranks support well (AUC 0.951) but is
  effectively binary (0 or 1), and the calibration-chosen threshold
  missed its risk target on held-out data (10% vs 5%). Keep
  collecting confidence; do not gate the direct answer on it.
- Conformal abstention: not implemented, rationale at the end.

## A. RARR-style claim recovery

### Mechanism

`src/tracebrief/recovery.py`, switch `TRACEBRIEF_RECOVER=1`
(default off; mock never runs it). After the first verification and
before synthesis, up to 3 dropped/downgraded claims per run
(dropped first) go through two stages:

1. Revision only: one batched rewrite trimmed to what the original
   excerpt supports (drop the unsupported qualifier, correct the
   number to the excerpt's value).
2. Retrieval (RARR proper), only for claims stage 1 could not
   salvage: one search query per claim, candidates fetched through
   the normal source path (classification, quarantine and extraction
   guardrails all apply; at most 2 productive sources per claim, at
   most 4 processed), rewrite against original + new excerpts.

Every rewrite must pass the full verifier as **kept**; a downgraded
rewrite does not ship and does not count as recovered, so recovery
cannot become a side door around the honesty gate. A rewrite that
duplicates an existing kept finding supersedes the original without
shipping twice. Original claim, query, search receipts, sources
added, rewrite, verdict and stage are all traced; the brief's
method note and `brief.json` carry the recovery report. All calls
are budgeted; budget exhaustion stops recovery and returns partial
results; a kill request propagates.

The two-stage order is itself an eval finding: the first version
searched before rewriting and recovered 0/4 (abstract-level search
results rarely contain the missing detail, and the rewrite model
declined). Adding the original excerpt to the rewrite prompt
recovered 3/4, all citing the original excerpt. Search cost is now
spent only where revision fails.

### Measurement

`tests/run_recovery_eval.py` replays 6 constructed unsupported
claims derived from `traces/b4-real-run` findings through the real
verifier and the real recovery path: 4 over-claims (true detail
beyond the excerpt: Transformer training time/GPUs, GPT-3 token
count, BERT-large configuration, BigBird 4096 tokens) and 2
false-number claims (35.0 BLEU, 90.5% GLUE). Production cap is 3
claims per run, so the eval runs two batches. Shipped claims before
and after are judged in one union batch with the citation-metrics
entailment judge, so judge variance cannot masquerade as a recovery
effect (observed in an earlier run: identical shipped sets scored
0.333 then 0.167 in separate batches). Results:
`tests/recovery-eval-results.md`.

Final run numbers:

- Initial verdict: kept 2, dropped 0, downgraded 4. The 2 kept
  claims were themselves unsupported (the BERT over-claim and the
  false 90.5% GLUE claim passed the verifier's model check);
  recovery never sees kept claims, so it cannot fix verifier false
  negatives. That is the mechanism's hard boundary.
- Attempted 4, recovered 4 (rate 1.000). Two earlier runs of
  near-final code recovered 3/4; treat the rate as "most, on a tiny
  constructed set", not a population estimate.
- False recoveries (recovered but judge says not entailed): 0.
- Citation recall of shipped claims: 0.167 -> 0.833. The remaining
  unsupported shipped claim is one of the verifier's false-kept
  claims, not a recovery product.
- Cost: 20 calls, 9,796 tokens for 4 claims (search/fetch/extract
  included), about 2,449 tokens per recovered claim. At the
  production cap of 3 claims that is roughly +26% tokens against
  the M3 live run's 28,206. Stage 1 alone is one batched call;
  retrieval dominates the cost.
- Where the value came from: 3 of 4 rewrites cite the original
  excerpt (trimming/correction). One cites a newly fetched source
  but changes the subject (35.0 BLEU for "our model" became the
  MoS-boosted Transformer's 29.5 BLEU): entailed and honestly
  cited, but it is a neighbouring claim, not the original one.
  Retrieval's contribution is real but small and drift-prone.

### Verdict

Adopt the mechanism behind its switch. It converts downgraded
(unconfirmed) claims into kept, accurately-scoped claims and
corrects false numbers, with the verifier gate intact and no false
recoveries observed. Do not flip the default yet: the eval set is
6 constructed claims, recovery rates varied 3/4 to 4/4 across runs,
and cost is material. Next step: one prospective live run with
`TRACEBRIEF_RECOVER=1` on a real topic; if it recovers without
false recoveries at acceptable token overhead, recommend default-on
to MK/Allen. A cheaper variant worth trying then: revision stage
default-on, retrieval stage opt-in.

## B. Risk-coverage thresholding on verbalised confidence

### Mechanism

`src/tracebrief/selective.py`: pure statistics (AUC as
Mann-Whitney with ties counting half, ECE, binned support rates,
risk-coverage curve, threshold choice maximising coverage subject
to a selective-risk target). Missing or out-of-range confidence
rows are dropped, never invented; abstain-all selective risk is
reported as undefined, not zero. No production behaviour changes:
the direct answer still only collects confidence.

### Measurement

`tests/run_risk_coverage.py` builds 40 claim families from the
b4/b5/m2/m3 traces, each an original finding plus a deterministically
corrupted twin (direction-swap 10, entity-swap 9, negation 9,
negation-removal 1, number-shift 2, unsupported-qualifier 9;
MiniCheck-style), 80 items total. Family-level split: a claim and
its corrupted twin always land in the same half, so near-copies
cannot leak between calibration and held-out. Support labels come
from the citation-metrics entailment judge (entailed = supported;
partial counts as unsupported, conservative). Supported 38,
unsupported 42 (partial 16). A judge reply that omits an item is
retried, never counted as unsupported.

Manual spot-check of 10 judge labels: 9 agree. The one disagreement
is a double-negation corruption ("does not not align") the judge
called entailed; evidence-conditioned confidence for that item was
0.0, i.e. the confidence signal was right where the label was
wrong. Two partial labels on original claims are judge-conservative
(excerpt supports the numbers, subject only in surrounding context).

Confidence was elicited two ways, batched, from the Gemini helper
(Groq was rate-limited during the measurement window; production
direct-answer confidence in the M3 run also came from Gemini):

- Evidence-conditioned (primary): statement + excerpt, confidence
  the excerpt supports the statement. Closest retrospective analogue
  of production direct-answer confidence.
- Claim-only (secondary): statement alone, confidence it is true.

Results (`tests/risk-coverage-results.md`):

Evidence-conditioned:

- AUC all 0.951, calibration 0.950, held-out 0.955; ECE 0.060.
- Confidence distribution is degenerate: 40 items at 1.0, 39 at
  0.0, 1 at 0.8. There is no graded signal to threshold; any
  threshold is a binary gate at 1.0.
- Top bin (0.95-1.00): 40 items, support rate 0.925. Bottom bin:
  39 items, support rate 0.026.
- Calibration threshold for selective risk <= 0.05: 1.000
  (coverage 0.500, risk 0.050). Held-out at that threshold:
  coverage 0.500, **risk 0.100** (2 of 20 answered unsupported,
  both judge-partial originals at confidence 1.0). The threshold
  does not hold.
- Answer-all selective risk 0.525 reflects the deliberately
  balanced corrupted dataset, not production prevalence.

Claim-only:

- AUC all 0.928, held-out 0.933; ECE 0.084. More graded
  distribution, but no calibration threshold answers anything at
  risk <= 0.05, and it measures prior belief, not citation support.

### Verdict

Do not adopt thresholding. The ranking signal is strong (AUC
0.951) but three facts block adoption: confidence is binary, so
thresholding adds nothing beyond a support classifier the verifier
already provides; the chosen threshold missed its 5% risk target
on held-out data (10%); and coverage numbers from a 50%-corrupted
set do not transfer to production, where direct-answer sentences
are generated from already-verified findings and M3 confidence was
uniformly 1.0, so a 1.0 gate would have changed nothing shipped.
Keep collecting verbalised confidence. Revisit only with a graded
confidence source (e.g. Groq elicitation, or sampled agreement)
and a prospective labelled set from real runs, sized so a 5% risk
target is measurable (hundreds of answered claims, not 20).

## Conformal abstention: not implemented

Conformal prediction would give finite-sample coverage guarantees
for an abstention rule, but the guarantee is only as good as the
calibration set's exchangeability with future runs. Here the
labelled set is 80 constructed items from four topics; production
topics drift every run, the judge labels are themselves noisy
(1/10 spot-checked labels wrong, partials counted conservatively),
and the underlying confidence score is binary, so conformal
quantiles would collapse to the same 1.0 gate measured above with
a guarantee statement the data cannot support. The practical value
over the empirical risk-coverage curve is therefore low until a
prospective, multi-topic labelled set exists. If that set is built
for the thresholding revisit, conformal calibration can be layered
on the same data at little extra cost.

## Follow-ups

1. Prospective live run with `TRACEBRIEF_RECOVER=1`; report
   recovery rate, false recoveries and token overhead on a real
   topic, then decide default-on (possibly revision-only default).
2. Verifier false-kept claims (2 of 6 constructed unsupported
   claims passed) are now the larger honesty leak; recovery cannot
   see them. A kept-claim audit pass is the natural next mechanism.
3. Collect direct-answer confidence across real runs (both models)
   to build the prospective labelled set B needs; until then no
   threshold, no conformal.
