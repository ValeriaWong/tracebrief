# Research notes — post-hackathon improvement survey (2026-12)

TraceBrief ranked T-217/519 at Agentware 2026. The reviewers praised the
honesty gates (verbatim excerpt checks, verifier dropping unsupported claims,
failed sources reported as not fetched) and the safety machinery (kill switch,
live status, append-only trace). They named four shortcomings:

1. The planner is a fixed three-question template; it should generate
   sub-questions with a model and add sources on its own.
2. No committed trace from running `brief.py` itself with real environment
   keys (live runs were driven through a test harness).
3. Trap Pack drivers should use repo-relative paths so anyone can reproduce
   the 14/6/0 result; injection patterns should generalise beyond the exact
   Trap Pack wording.
4. Synthesis should answer the research question directly and identify
   disagreements across different wording (paraphrase-level conflicts that
   word-overlap matching misses).

This note surveys public approaches in three areas — research agents,
citation verification, abstention — plus injection-detection generalisation,
and picks reproducible candidates. Mechanisms only; no code is copied.
Constraints: Python 3.11+ standard library only, free-tier model APIs
(Groq / Gemini), per-run budget cap (~60k tokens).

## Search boundary

16 English web queries (2026-12-17) covering the three areas plus injection
detection. Sources are mostly arXiv/ACL paper pages and project pages;
secondary summaries are marked as such in the working draft, and numbers
below are paper-reported, not independently verified. Not covered: Chinese
literature, full-text reading behind paywalls, embedding model selection,
multimodal paths, GPU approaches (out of scope for the free CPU budget).
Two 2026 preprints cited for mechanisms (evidence-gap loops, LODO injection
evaluation) are unverified and used for mechanism ideas only.

## Shortlist (adopted)

### 1. Perspective-guided sub-question generation (STORM) — shortcoming 1

STORM (NAACL 2024, arXiv:2402.14207) discovers multiple perspectives on a
topic, simulates writer–expert conversations per perspective, and curates
the collected information into an outline. Adapted here: one call proposes
3–4 perspectives, one or two calls generate sub-questions per perspective,
and after fetching, one call generates follow-up search queries from the
evidence actually retrieved. Pure prompting, zero dependencies, roughly
3–6 extra calls (5k–12k tokens) per run. Measured by distinct sub-question
count, cited-source count, and unresolved count on fixed test topics
against the template planner. This is the M2 main line.

### 2. Three-state retrieval evaluation with corrective source-adding (CRAG) — shortcomings 1, 4

CRAG (arXiv:2401.15884) inserts a retrieval evaluator that grades retrieved
material and triggers one of three actions: Correct (refine and use),
Ambiguous (refine plus external search), Incorrect (discard and search).
The original evaluator is a fine-tuned T5; here it becomes one batched LLM
scoring call over fetched sources per sub-question, with rule-based
thresholds, and corrective searches go through the existing arXiv /
Semantic Scholar / OpenAlex interfaces. This supplies the trigger and
stopping condition for self-adding sources, and connects to the existing
`unresolved` honesty marking. Measured on deliberately off-topic source
sets: does the evaluator trigger corrective search, and does verifier
retention recover afterwards; false-trigger rate on normal inputs.
M2 main line, combined with the perspective planner. An evidence-gap
sufficiency loop (multi-round variant) is the fallback if budget allows a
second round.

### 3. Likert pairwise contradiction judgement (ContraCrow) — shortcoming 4

ContraCrow (in the PaperQA2 paper, arXiv:2409.13740) extracts verifiable
claims and scores contradiction evidence on an 11-point Likert scale
(0 = full agreement, 10 = direct contradiction, 5 = no evidence), reporting
AUC 0.842 on its ContraDetect benchmark. TraceBrief's setting is internal:
conflicts among already-fetched sources. Candidate pairs come from
entity/number anchoring plus same-sub-question grouping (capped, e.g.
10 pairs per run), judged in one or two batched calls. The graded scale and
the explicit no-evidence band fit the existing side-by-side conflict
presentation. Measured on a held-out set of paraphrased agreement pairs and
paraphrased contradiction pairs (e.g. "square of the length" vs "O(N²)",
numeric conflicts, direction conflicts): detection rate, false-alarm rate,
and the honesty check that a conflict-free dataset still reports zero.
M3 main line.

### 4. Citation metrics harness (ALCE + FActScore) — shortcoming 4, global yardstick

ALCE (arXiv:2305.14627) defines citation recall (share of statements whose
cited passages jointly entail the statement) and citation precision (share
of citations that are not irrelevant), originally judged by a T5-11B NLI
model. FActScore (arXiv:2305.14251) decomposes text into atomic facts and
reports the supported share. Both are reimplemented as offline evaluation:
batched LLM entailment judgements, 1–3 calls per brief, outside the per-run
budget. Without a yardstick, improvements in M2–M4 cannot be accepted or
rejected on numbers. First step: back-compute both metrics on the existing
B4/B5 run traces as the baseline, then re-measure each milestone the same
way. Note that same-named metrics differ across papers; definitions used
here follow ALCE/FActScore as cited.

### 5. Injection-detection cascade + leave-one-type-out evaluation — shortcoming 3

Cheap checks first, expensive checks only on the grey zone: existing rules
and canary checks, then an LLM judge only for inputs that contain
instruction-like language but match no rule, with the inspected text
isolated as data and the output constrained to an enum. Generalisation is
measured with a leave-one-type-out protocol (tune rules without one trap
type, test on it) plus a self-written held-out set of paraphrased hostile
inputs outside the Trap Pack, so the generalisation number is not
self-deceiving. M4 main line, together with repo-relative trap drivers.

### Folded in / later

- Selective-answering double metrics (answered vs unresolved counts,
  precision vs accuracy; PaperQA2 reports 21.9% "insufficient information"
  on LitQA2) and a verbalised-confidence field on direct-answer claims are
  near-zero cost and fold into M3. The verbalised-confidence calibration
  result (Tian et al., EMNLP 2023) comes from 2023 models and must be
  self-tested on current Groq/Gemini models before any threshold relies
  on it.
- Risk–coverage thresholds and conformal abstention need a labelled
  calibration set; they are M6 exploration candidates, not main line.
- Shortcoming 2 needs no research candidate: the accepted practice is a
  public metric definition, a reproducible command, and a committed sample
  trace, which is what M5 does.

## Other candidates considered

| Approach | Area | Shortcoming | Incremental cost | Verdict |
|---|---|---|---|---|
| GPT-Researcher planner–executor shape | research agent | 1 | 1–2 calls | Borrow the shape (sub-questions and search queries generated separately, per-sub-question receipts); full stack excluded (LangGraph, paid search) |
| PaperQA2 RCS-lite + one-hop citation traversal | research agent | 1 | 1–2 calls + API | Borrow both sub-mechanisms if M2 budget allows; full system excluded (embeddings, PDF parsing, ~$1–3/question) |
| Self-RAG reflection fields, prompt version | research agent | 1, 4 | ~0 | Low-priority increment (IsRel/IsSup/IsUse fields); original needs fine-tuning, excluded |
| Evidence-gap sufficiency loop | research agent | 1, 4 | 1 call/round, ≤2 rounds | Fallback second round for CRAG |
| MiniCheck synthetic-corruption test set | citation | 4 | one-off generation | Borrow the idea to test verifier robustness; model itself excluded (weights + dependencies) |
| RARR retrofit attribution | citation | 4 | 1–2 calls | Candidate if deleted claims prove recoverable; rewrite must re-pass the verifier |
| Self-consistency agreement rate | abstention | 4 | k× calls, small scale only | Backup uncertainty signal |
| Ready-made injection classifiers (Prompt Guard etc.) | injection | 3 | weights + dependencies | Excluded: breaks zero-dependency, indirect-injection detection reported weak; reference numbers only |

Excluded outright: Self-RAG original and Deep Research RL training (need
training infrastructure), GPT-Researcher/PaperQA2 full stacks (dependencies
and cost), CRAG's fine-tuned evaluator and paid search, MiniCheck and
Prompt Guard model weights, geometry-based conformal abstention (needs
model internals), learnable conformal abstention (data/complexity far
beyond current scale), Co-STORM multi-agent discussion (coordination cost
does not fit a single-agent budget; not surveyed in depth).

## Milestone mapping

- M2 planner: STORM perspectives + CRAG three-state corrective adding;
  citation-metrics baseline computed first.
- M3 synthesis: direct-answer section + ContraCrow-style Likert conflict
  judgement; selective-answering counts and verbalised confidence folded in.
- M4 guardrails: repo-relative trap drivers, detection cascade,
  leave-one-type-out + paraphrase held-out evaluation.
- M5 evidence: `brief.py` itself with real environment keys, trace
  committed.
- M6 exploration: 1–2 of {risk–coverage thresholds, conformal abstention,
  RARR-style claim recovery, RCS-lite / citation traversal} reproduced and
  measured against the baseline, with an adopt/reject verdict.

## Sources

- STORM: https://storm-project.stanford.edu/research/storm/ · arXiv:2402.14207
- CRAG: arXiv:2401.15884
- PaperQA2 / ContraCrow: arXiv:2409.13740
- ALCE: arXiv:2305.14627
- FActScore: arXiv:2305.14251
- RARR: arXiv:2210.08726
- MiniCheck: arXiv:2404.10774
- Self-RAG: arXiv:2310.11511
- Verbalised confidence: arXiv:2305.14975
- Abstention survey: Know Your Limits, TACL 2025 (aclanthology.org/2025.tacl-1.26)
