# B2 live validation notes (2026-11-28)

Extraction prompts validated against the real models via the connector
helpers (not through brief.py, which reads keys from the environment
that this session does not have). All four calls used the exact prompt
`src/tracebrief/extractor.py` builds (system + per-source prompt,
max_tokens 8192).

## Papers (fetched live via arXiv, saved in tests/live_papers_abstracts.json)

- paper-01: arXiv:1706.03762 "Attention Is All You Need" (2017)
- paper-02: arXiv:1810.04805 "BERT" (2018; the prep fixture said 2019
  for the venue year — left as is, noted for B5)
- paper-03: arXiv:2005.14165 "Language Models are Few-Shot Learners"
  (GPT-3, 2020; the prep fixture wrongly said 2005.11401 — fixed in
  fixtures/papers.json and fixtures/run-input.example.json)

## Results (Groq openai/gpt-oss-120b, primary)

| paper | tokens | events | kinds | problems |
|-------|--------|--------|-------|----------|
| paper-01 | 1921 | 4 | method, main_result x3 | none |
| paper-02 | 1906 | 4 | method, main_result x3 | 2x "excerpt normalized to source punctuation" |
| paper-03 | 2720 | 4 | research_question, method, main_result, limitation | none |

Hand-check: every statement is supported by its abstract; every stored
excerpt is an exact slice of the abstract. No model invented a
limitation or a research question where the abstract has none
(paper-01 has neither; paper-03's limitation is genuinely in the
abstract). Paper-02's E3 statement is a sentence fragment ("MultiNLI
accuracy to 86.7% ...") — supported, just clipped; acceptable.

## Gemini backup (gemini-3.5-flash-lite, on paper-02)

4 events, kinds research_question / method / main_result / main_result,
no problems. The fallback path works with a different model.

## Finding fixed during validation: Unicode-dash verbatim gate

On the first paper-02 run the gate dropped 2 of 4 events: the model
re-typed quotes with U+2011 non-breaking hyphens where the abstract
has ASCII hyphens ("pre‑train" vs "pre-train"), so a byte-exact
verbatim check failed on otherwise perfect quotes. Fix in
`src/tracebrief/extractor.py`: normalize Unicode dashes/quotes/zero-
width chars before matching, and store the exact source slice found
by an index-mapped search (`_find_verbatim`). After the fix paper-02
validates to 4/4 events, with the two normalizations recorded as
notes (not drops). Regression test: "unicode-dash excerpt kept" in
tests/test_extractor_verifier.py. A second bug found by the same test:
rescue notes were never appended to the problems list — fixed.

## Verifier on the real event sets (deterministic layer, mock=True)

All three papers: verdict pass, 4 kept, 0 dropped, 0 downgraded.
The model-check layer is covered by fake-client tests only — it needs
keys and cannot run through brief.py in this session.

## Not done here (needs keys in the environment)

- End-to-end LIVE run through brief.py itself (no keys in this
  session; live mode without keys correctly refuses with exit 2).
- Kill switch on a live run; Live Monitor with real token/cost on a
  live run. Both are exercised in mock mode and in unit tests.
