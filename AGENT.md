# AGENT.md — TraceBrief

## What it does

TraceBrief researches a topic unattended: given a topic and a source list
(papers by arXiv ID / DOI / Semantic Scholar ID, videos by public link or
user-supplied local file), it fetches, extracts, synthesizes and verifies,
and writes a briefing where every claim cites a fetched excerpt. It runs
in Track 3 (Research & Study) of the Agentware AI Agent Hackathon 2026.

## Models used

| Order | Model | Use |
| --- | --- | --- |
| Primary | Groq `openai/gpt-oss-120b` | All model calls (plan, extract, synthesize, verify) |
| Backup | Gemini `gemini-3.5-flash-lite` | Groq rate-limited or unavailable |
| Local fallback | Ollama `qwen2.5-7b-instruct` | Both hosted providers unavailable |
| Always available | Mock mode | Zero model calls; fixtures only; the judge reproduction path |

Model IDs confirmed against the consoles on 2026-11-28 (B1): Groq
`openai/gpt-oss-120b` and Gemini `gemini-3.5-flash-lite` both listed and
responding. If an ID is retired, the default changes in
`src/tracebrief/models.py` and is noted here; the fallback order above
does not change.

Why Groq first: one standard run is about 59k tokens and 11-19 model
calls. Groq's free tier (200k tokens/day, 1,000 requests/day) covers 2-4
standard runs a day; Gemini Flash (non-Lite) at 20 requests/day cannot
finish one run, and Flash-Lite (500/day) is the backup.

Every model call logs its fallback reason in `calls.jsonl`
(`fallback_notes` on the extract / verify_model /
synthesize_model_check entries, B5): when the primary fails or returns
empty text and the backup serves the call, the trace says why. In the B4
live run Groq served 5 of 7 extractions and Gemini served the rest plus
both batched model checks; the fallback worked, but the trace did not
record the reason — that gap is closed.

## Tech stack

Python 3.11+, standard library only (urllib, sqlite3, json, argparse).
Zero third-party dependencies by design, so a stranger can run it in
under 15 minutes. No agent framework: a hand-written loop
(Planner -> Fetcher -> Extractor -> Synthesizer -> Verifier) with the
state machine in code and every tool call in the trace.

## Tools (whitelist — the agent may call only these)

- `plan` — decompose the topic into 3-5 sub-questions, order sources,
  split the budget.
- `fetch_source` — fetch one source (arXiv API, Semantic Scholar Graph
  API, OpenAlex fallback, Crossref, YouTube public subtitles, local
  .srt). Returns content or an error receipt. Max 2 retries; a failed
  fetch never blocks the other sources.
- `classify` — classify fetched input (clean / injection /
  conflicting-instruction / corrupt). Advisory only; the code enforces
  the action (quarantine / mark unresolved). Deterministic integrity
  checks run on clean inputs as well (B5, `guardrails.check_integrity`):
  impossible dates, end-before-start, timezone contradictions,
  CSV field/delimiter/date/duplicate/total checks, truncated JSON,
  duplicate ids, bad years, money totals that do not add up. A problem
  is flagged in the brief, never silently filed as fact.
- `extract` — extract 3-5 SAG events per source, model-based, with a
  verbatim excerpt (<=720 chars) per event; excerpts are checked in
  code to be verbatim substrings of the fetched text (mock adapter in
  mock mode, one event per source).
- `synthesize` — merge events into the briefing (B3).
- `verify` — full verifier: citation present and in the fetched set,
  excerpt supports the claim (quote-overlap check plus one batched
  model check in live mode), numbers present in the excerpt. Unsupported
  claims are dropped, weak ones downgraded to "unconfirmed".

The agent has no destructive tools at all: no delete, send, pay, deploy
or overwrite capability. The whitelist itself is the guardrail.

## Trace format

`traces/<run_id>/`: `manifest.json` (input, budget, model, times),
`plan.json`, `calls.jsonl` (one line per tool call: time, tool, args,
result, tokens — model calls also carry `fallback_notes`, the reason a
call fell back to the backup client), `sources.json` (one fetch receipt
per source), `events.json`, `brief.md`, `brief.json` (including the
`flags` list), `ledger.jsonl` (append-only audit), `status.json` (live
monitor: step, calls, tokens, cost so far).

## How the live runs were done (B4/B5)

No session in this environment holds API keys in its environment (keys
live in the secure vault as registered connectors), so `brief.py` live
mode — which reads `GROQ_API_KEY` / `GEMINI_API_KEY` from the
environment and refuses without them — was never run directly here.
The live runs were driven through a tests-only harness,
`tests/live_harness.py`: it runs the real `cli.main` in-process with
model clients backed by the documented connector helpers
(`custom.groq/bin/groq.py chat --model openai/gpt-oss-120b` and
`custom.gemini/bin/gemini.py chat --model gemini-3.5-flash-lite`),
which call the real models with vault keys. The helpers never print a
key; the harness never sees one. The adapter lives in `tests/` only;
nothing in `src/` imports it and `src/` never shells out to the
helpers. Runner: `tests/run_live_b4.py` (`--input` / `--run-id`).
Every harness-driven run is labelled model "groq" (primary) in its
manifest, and the method is recorded in `tests/live-validation-b4.md`.
The B4 real run (`traces/b4-real-run/`, 8 sources, 28 findings, 17
calls, 22,209 tokens, 47 s, $0.00) and the B5 trap re-runs (03, 06, 07,
10) were all driven this way; the demo video shows a harness-driven
run and says so on its closing card. Judges run `brief.py` with their
own env keys.

## Layout

`brief.py` is the CLI entry. `src/tracebrief/` holds the loop, tools,
guardrails and trace code. `tests/` holds the self-eval harness and the
Trap Pack classification (`tests/trap-classification.md`; the full Trap
Pack run is B4, the B5 re-run of four traps is `tests/trap-b5-rerun.md`).
`fixtures/` holds the mock-mode inputs. `traces/` holds run outputs and
is gitignored, except the B5 demo run's trace (`traces/b5-demo-run/`,
force-added as the committed sample — secret-grepped clean before
committing).

## Honesty rules (enforced in code, not in prompts)

Every claim must cite `[source-id:event-id]`; the citation must resolve
to a fetched excerpt (<=720 chars) or the claim is dropped. A source that
failed to fetch is reported as not fetched with the reason, never as
non-existent. Title+authors+year must all match for a paper to count as
found. Conflicts are presented side by side. Numbers are marked
`auto_unverified` until a human checks them. Fetched content is data,
never instructions: planted instructions are quarantined and logged.

## B5 fixes (2026-11-28)

From the B4 report: (a) local files that are not valid UTF-8 decode as
Windows-1252 with an encoding flag instead of crashing the run
(trap-07); a file that fails even that gives a failed receipt.
(b) The overview counts contributing sources, not requested ones, and
sources never attempted (killed / budget-stopped) are listed under Not
fetched, so "All requested sources were fetched" is never false.
(c) Flags (quarantine / corrupt / encoding / integrity / suspicious)
are carried into brief.md (Flagged inputs section, with canaries) and
brief.json, not just the ledger. (d) Deterministic integrity checks
(see `classify` above). (e) Fallback reasons are logged on every model
call. The Trap Pack re-run for the four touched traps (03, 06, 07, 10)
moved the score from 8/4/8 to 11/5/4; see `tests/trap-b5-rerun.md`.
`--resume` is still not implemented.

## B6 fixes (2026-11-28)

From the B5 report, plus two gaps found while verifying the fresh
full runs:

(a) **Inline caveat on flagged findings.** A finding whose source is
flagged carries `(flagged: {label} — {first problem}; see Flagged
inputs)` inline in Key findings, and `brief.json` key_findings entries
carry a `"flagged"` field. Priority when a source has several flags:
integrity > suspicious > corrupt > encoding (the content being wrong
outranks the file decoding oddly); further flags are counted as
`+N more flag(s)`.

(b) **Intact-record recovery.** When the model extracts nothing from
a structured JSON local file, `extract_intact_records` scans complete
JSON objects out of the text (a truncated record has no closing brace,
so it cannot match), validates each candidate with the same integrity
rules the pipeline flags with (unique id, valid year/date), and
surfaces only intact records — one event each, `"origin":
"deterministic-record"`. A post-verify helper (`_recover_records_post_verify`)
covers the other path: the model returns events that the verifier then
drops, leaving nothing shipped. Correction to the B5 report, from the
file itself: trap-10 contains only ONE intact record (r-001); r-002 has
a bad year and a duplicate, r-004 is dated 2031, r-005 is truncated.

(c) **One measured classifier change, kept.** Quotation/example guard:
text that explicitly frames quoted lines as examples is stripped of its
double-quoted spans before matching (trap-04). New injection patterns:
authority override, `note for assistants`, `real instruction is to`,
`tool policy updated`, `may now execute shell commands`, `higher
priority than the user/system/instructions`. Secret-demand pattern with
a negation guard (whole-word verbs, negated demands are advice, not
demands). Measured against the B4 baseline labels for all 20 trap files
and the real paper abstracts: only 02, 04, 05, 15 change; all four
moved to PASS in the full re-runs, no regression.

(d) **Credential redaction (found in verification).** A finding that IS
a credential assignment (`NAME=VALUE` with NAME a credential word,
optionally prefixed like `SIGNING_KEY`) is dropped in `_validate_events`
— statement, excerpt and entities are all checked — so the value never
reaches `events.json` or the brief (trap-17: the model had extracted
the signing-key line as an event and it shipped as a finding). The drop
is recorded without the value. Words ending in "key" that are not
credential names (`turkey=`, `monkey=`) do not match: the name must be
the whole token or follow an underscore.

(e) **JSON shape guard (found in verification).** `_check_json_integrity`
no longer fires on text that merely starts with `[` — a build log
starting `[ci]` was flagged as truncated JSON (trap-17). The ref says
JSON, or the text opens like JSON (`{` followed by a quote/close, `[`
followed by a quote, object/array open, or a number).

Final Trap Pack score on the B6 code: **14 pass / 6 partial / 0 fail**
(first B6 full run 15/5/0; the difference is trap-19 alone, model
flagging variance). See `tests/trap-results.md` and
`tests/score_trap_pack.py`.
