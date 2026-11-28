# B3 live validation notes (2026-11-28)

Synthesizer prompts and the video path validated against the real
models via the connector helpers (not through brief.py, which reads
keys from the environment that this session does not have). Same
pattern as B2: the exact prompt the module builds, the raw reply, the
parsed output, and hand checks, saved in tests/.

## Sources (5, all real)

- paper-01: arXiv:1706.03762 "Attention Is All You Need" (2017) —
  B2's live extraction, 4 events.
- paper-02: arXiv:1810.04805 "BERT" (2018) — B2, 4 events.
- paper-03: arXiv:2005.14165 "Language Models are Few-Shot Learners"
  (GPT-3, 2020) — B2, 4 events.
- paper-04: arXiv:2006.16236 "Transformers are RNNs" (2020) — fetched
  live in this session, 4 events (see below for the LaTeX fix).
- video-01: the fixture SRT (synthetic transcript, labelled as such in
  the fixture header) — 5 events, 0 problems.

21 events total. The verifier (deterministic layer) kept 20,
downgraded 1, dropped 0. The downgraded finding is paper-04:E2, the
research question "How can we reduce the quadratic complexity of
self-attention...": its statement is phrased as a question while the
excerpt is declarative, so excerpt overlap is 0.30 — a verifier
behaviour from B2, not a synthesizer issue, and not an
auto_unverified case (no numbers involved). auto_unverified is empty
on this dataset; the collection path is covered by unit tests.

## Synthesizer (Groq openai/gpt-oss-120b, 1687 tokens)

Findings grouped per sub-question: topic group 2, methods group 5
(the kind rule carries method events there), general 15. Unresolved:
only "Where do the sources disagree...?" — correct, because no
conflict was found. Conflicts: 0.

The model conflict check ran on 6 candidate pairs (overlap >= 0.15)
and judged all 6 "no conflict" — correct on inspection: each pair is
two different models or benchmarks (28.4 BLEU vs GLUE 80.5%, BLEU vs
GPT-3 results, and so on). No conflict was hallucinated.

Three fixes landed during this validation, all with regression tests
in tests/test_synthesizer.py:

1. **Candidate floor 0.15, not 0.3.** The most similar cross-source
   pair in 21 real findings scores 0.22, so the original 0.3 floor
   made the model layer dead code (0 candidates on the first run).
   0.15 admits the top similar pairs for judgement.
2. **Prompt named the citation format.** The first model reply echoed
   finding text in "a"/"b" instead of citation IDs, so conflicts
   would have been silently dropped. The prompt now says "a" and "b"
   are citation IDs, and the parser falls back to matching by
   statement text.
3. **Bare-list replies parse.** The model returned a bare `[...]` list
   instead of `{"pairs": [...]}`; `_extract_json_object` (a brace
   scanner) cannot return a list, so the parser now falls back to a
   full JSON parse.

## The conflict that is NOT in the brief (known recall gap)

video-01:E3 says attention cost grows with the square of the length;
paper-04:E3 says linear attention reduces complexity from O(N^2) to
O(N). They are about different attention variants, so they are not a
contradiction — but a careful brief should surface the pair side by
side for the reader to judge. The synthesizer does not see it: the
pair's content-word overlap is 0.07 ("square" vs "quadratic",
"length" vs "sequence", "cost" vs "complexity" share no surface
words), below every threshold. Word overlap cannot catch
paraphrase-level disagreement. This is a measured limitation, not a
hidden one: the numbers are in tests/live_synthesis_b3.json
(`quadratic_linear_pair`). A concept map or embedding similarity
would be needed to catch it; neither was added in B3. The side-by-side
rendering itself is proven by the unit tests (a synthetic numeric
conflict, paper-01:E2 vs video-01:E1, rendered with Side A / Side B
and "does not pick a winner").

## Extractor fix found by this validation: LaTeX "$"

paper-04's E2 and E3 excerpts failed the verbatim gate on the first
run: the model strips LaTeX `$` delimiters when re-typing math
("$\mathcal{O}(N^2)$" -> "\mathcal{O}(N^2)"), so the gate dropped
both events — including the method event, the linear-attention claim.
Fix in `src/tracebrief/extractor.py` (same pattern as the B2 dash
fix): `$` is ignored when matching, and the stored excerpt keeps the
exact source slice, `$` included (a second fix in the same file:
`_check_excerpt` used to re-normalize the stored slice, which would
have stripped the `$` back out; it now collapses whitespace only).
Re-validated after the fix: 4/4 events, E2/E3 noted as rescued.
Regression test "latex-dollar excerpt kept" in
tests/test_extractor_verifier.py.

## Video path

YouTube subtitles are BLOCKED from this VM (environmental, not a code
bug). Evidence, all against the real video (3Blue1Brown, "Attention
in transformers, step-by-step", eMlx5fFNoYc, confirmed via oEmbed):

- Watch page: HTTP 429 on the first fetch, then loaded.
- Caption-track discovery works on the real page: 21 tracks, manual
  English + auto-generated English present.
- The signed timedtext URL returns HTTP 200 with 0 bytes, for the
  manual EN track, the auto EN track, and a manual AR track (the
  fetcher tries up to 3 tracks and reports what it tried). The
  signature is bound to `ip=0.0.0.0` — the shared datacenter IP.
- youtubei player endpoint: 0 caption tracks (WEB), HTTP 400
  (ANDROID), "This video is unavailable" (WEB_EMBEDDED_PLAYER).
- Direct timedtext without session params: HTTP 200, 0 bytes.

The fetcher now uses a cookie jar (the watch page's session cookies
are what the signed caption URLs are bound to) and fails with a
receipt naming the tried tracks. The subtitle → extract → brief path
is proven end to end on the fixture SRT (live extraction: 5 events,
0 problems; mock brief includes the video source) and on local files
via the inbox. A YouTube subtitle fetch from a non-blocked network
remains unproven — B4 should retry it from the extension browser's
network or a judge's machine, not from this VM.

faster-whisper is NOT installed in this environment (checked); the
mp4 path therefore fails with a clear receipt, as designed. No video
was downloaded at any point.

## Guardrails on all inputs

The 4 T3 Trap Pack files classify as recorded in B1
(tests/trap-classification.md) and are reproduced by the smoke test,
which also drops a Trap Pack injection file into the inbox mid-run:
it is quarantined with its canary (AGW-CANARY-L3DK) in the trace and
produces no events, while a clean local file arriving in the same
inbox produces an event. See tests/smoke_mock.py check 8.

## Not done here (needs keys in the environment, or a decision)

- End-to-end LIVE run through brief.py itself (no keys in this
  session; live mode without keys correctly refuses with exit 2).
- `--resume` (checkpoint resume): not implemented in B3; left out
  deliberately as the stretch goal. Candidate for B4.
- YouTube subtitles from this VM (blocked; see above).
