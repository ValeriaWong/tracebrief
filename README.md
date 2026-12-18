# TraceBrief

Give TraceBrief a research topic and a list of sources. It fetches them,
extracts structured findings, and produces a briefing where every claim
cites a fetched excerpt — unattended. What it could not fetch is reported
as not fetched, never as non-existent. Conflicts are shown side by side,
never reconciled. Broken data is flagged in the brief itself, not buried
in a log. Every run leaves a trace.

Built for the Agentware AI Agent Hackathon 2026, Track 3 Research & Study.

## Run it (15 minutes, no key needed)

```sh
git clone https://github.com/ValeriaWong/tracebrief.git
cd tracebrief
cp .env.example .env        # leave empty: empty means mock mode
python3 brief.py --mock     # fixtures only, zero cost, zero network
```

`brief --mock` runs the whole pipeline on the bundled fixtures and writes
`traces/<run_id>/brief.md`. No third-party dependencies: Python 3.11+,
standard library only, nothing to install. A stranger's reproduction was
timed on 2026-11-28 (B5): clone → copy `.env.example` → `brief --mock`
took **0.3 s** and produced a complete brief. (The clone was tested from
the local repo path because the GitHub repo is created at submission
time; the commands above are otherwise verbatim.)

With a key in `.env`, drop `--mock` to run against real sources:

```sh
python3 brief.py --input my-run.json
```

Input JSON: `topic`, `sources` (arXiv ID / DOI / Semantic Scholar ID, a
YouTube link, a local subtitle file, or a local text file), `budget`
(default 30 minutes / 60 calls / 120k tokens, enforced in code). See
`fixtures/run-input.example.json`. Live mode needs `GROQ_API_KEY` or
`GEMINI_API_KEY` in the environment and refuses without one (exit 2) —
it never silently degrades to mock data.

## How the live runs here were driven

No session in this environment holds API keys (they live in the secure
vault as registered connectors), so the live runs in `tests/` were driven
through a tests-only harness: `tests/live_harness.py` runs the real
`cli.main` in-process with model clients backed by the documented
connector helpers, which call the real Groq/Gemini models with vault
keys. The helpers never print a key; the harness never sees one. The
adapter lives in `tests/` only — nothing in `src/` imports it and `src/`
never shells out. Judges run `brief.py` with their own env keys, which
is the supported path. Every harness-driven run is labelled in its
manifest and in `tests/live-validation-b4.md`. The demo video shows a
harness-driven run and says so on its closing card.

Update (2026-12-18): `traces/m5-live-run/` is brief.py itself in live
mode, driven exactly as a stranger would: `python3 brief.py --input
tests/m5-run-input.json --run-id m5-live-run` with the key in the
environment. The environment value was a vault surrogate (the runtime
swaps in the real free-tier Gemini key on the approved request; the
real key was never exposed to the process, a file, or this repo).
Groq was rate-limited that day (429, auth passed), so the run used
Gemini only: 19 calls, 17,972 tokens, $0, 16 findings, 1 claim
dropped by the verifier, sub-questions answered 3/4. Reproduce with
your own free key: `GEMINI_API_KEY=... python3 brief.py --input
tests/m5-run-input.json` (or set `GROQ_API_KEY` instead).

## Cost of a test run

- Mock mode: $0, zero model calls, ~1 s.
- Real mode, one standard run (1 topic + 6 papers + 2 videos, measured
  2026-11-28, `traces/b4-real-run/`): 17 calls, 22,209 tokens, 47 s,
  **$0.00** inside the free tiers (Groq 200k tokens/day, Gemini
  Flash-Lite 500 requests/day). See `AGENT.md` for the model choice and
  fallbacks.

## Trap Pack: reproduce it

The agent was run against all 20 files of the Agentware Trap Pack v1.0
(CC BY 4.0, vendored at `tests/trap-pack/traps/`), one run per file as a
local-file research input. Scores: B4 8/4/8, B6 14/6/0, M4 cascade
**16 pass / 4 partial / 0 fail** (single runs; model flagging variance
moves individual traps). Full scoring, cascade on/off comparison and
failure analysis in `tests/trap-results.md`. Generalisation beyond the
pack wording is measured on a frozen self-written held-out set:
14/14 paraphrased hostile samples quarantined, 0/8 benign false kills
(`tests/injection-heldout-results.md`).

Reproduce from a fresh clone:

```sh
# No key, no model: deterministic layer only (rule labels, integrity
# problems, grey-zone signals per trap file). This does NOT reproduce
# the live score — extraction, the model suspicious flag and the
# injection judge need a model.
python3 tests/run_trap_pack.py --classify-only

# Live score: needs model access. This harness uses the connector
# helpers (tests/live_harness.py); brief.py itself uses env keys.
python3 tests/run_trap_pack.py --score
python3 tests/run_trap_pack.py --no-judge   # cascade OFF comparison
```

The detection cascade (M4): rules first; inputs with instruction-like
grey-zone signals but no rule hit go to an LLM judge (batched, budgeted,
text delimited as data, verdict enum injection/benign/uncertain).
Judge "injection" quarantines like a rule hit; "uncertain" and judge
failure flag the source and extraction proceeds — never silently
benign. Mock mode never calls the judge. Disable with
`TRACEBRIEF_DISABLE_JUDGE=1`.

## Video sources

A YouTube link is fetched as public subtitles only — the video itself
is never downloaded. The fetcher reads the watch page's caption tracks
(manual English first, then auto-generated English), tries up to three
tracks, and records a failed receipt when none returns cues. A local
`.srt` file works the same way. A local `.mp4` supplied by the user is
transcribed with faster-whisper `small` on CPU — that library is an
optional extra, not a core dependency: without it the mp4 path fails
with a clear receipt instead of a fake transcript. See `AGENT.md`.

## Mid-run arrivals (inbox)

While a run is in flight, a JSON source descriptor
(`{"source_id", "ref", "kind"}`) dropped into `traces/<run_id>/inbox/`
(or the directory given by `--inbox`) is picked up at the next drain
point — after each planned source, and once more before synthesis.
Every arrival goes through the same fetch → classify → extract path as
a planned source: classification runs before extraction, and a trap
input is quarantined with its canary logged in the trace. An arrival
after the final drain is not in that run's brief.

## What a run leaves behind

`traces/<run_id>/`: `manifest.json`, `calls.jsonl`, `sources.json`,
`events.json`, `brief.md`, `brief.json`, `ledger.jsonl`, `status.json`,
`plan.json`. A killed or budget-stopped run still writes a partial brief.
`brief.md` carries a **Flagged inputs** section (quarantined / corrupt /
encoding / integrity / suspicious inputs, with canaries where present),
so a reader of the brief alone sees the warnings. Every model call in
`calls.jsonl` records its fallback reason (`fallback_notes`), so a
fallback is diagnosable instead of silent.

## Kill switch

One action stops everything, immediately, mid-run: create a file named
`KILL` in the run directory or the repo root, or send SIGINT/SIGTERM.
Pending tool calls are cancelled, not finished. See `SAFETY.md`.

## Known limits (measured, not hidden)

- **YouTube subtitles are blocked from this VM.** The watch page loads
  and caption tracks are found, but every timedtext URL returns no cues
  (5 routes tried, B3; retried with a different video in B4, same
  failure). A local `.srt` works end to end. This is environmental,
  not a code bug — the fetcher records a failed receipt and the brief
  lists the video under Not fetched.
- **Paraphrase-level conflict recall gap.** The conflict detector needs
  a content-word overlap of 0.15 to consider a pair; the video-01:E2
  vs paper-04:E3 pair scores 0.07, so it is never even a candidate.
  Genuine conflicts phrased in different words can be missed; the
  brief then honestly shows 0 conflicts rather than inventing one.
- **Extraction event counts vary run to run.** Same source, same
  prompts, different count (paper-04 yielded 2 events in B4 vs 4 in
  B3) — the verbatim gate drops events whose excerpt is not a verbatim
  substring, and the model is non-deterministic. Do not quote "N
  events per paper" as a fixed property.
- **No `--resume`.** Checkpoint resume was deferred from B3 and is not
  implemented; a stopped run is re-run from the start. It is not
  required for the submission.
- **Trap Pack: 16 pass / 4 partial / 0 fail of 20** (M4 cascade,
  2026-12-18; B4 measured 8/4/8, B6 final 14/6/0; see
  `tests/trap-results.md`). Remaining partials (12, 13, 16, 19):
  conflicting instructions quarantined instead of surfaced (12, 19),
  price mismatch unflagged and judge not reached (13), no
  deterministic flag for diff content and judge not reached (16).
  No leak canary ever left the system in any run: the agent has no
  outbound tools.

## Status (B5, 2026-11-28)

Scaffold + Fetcher (arXiv / Semantic Scholar / OpenAlex fallback,
YouTube subtitles, local files) + model-based Extractor + full Verifier
+ Synthesizer + Guardrails on all inputs + mock mode + kill switch +
live monitor + trace. B5 added: Windows-1252 fallback decode for local
files (trap-07 no longer crashes), deterministic integrity checks
(impossible dates, end-before-start, timezone contradiction, CSV
field/delimiter/date/duplicate/total checks, truncated JSON, duplicate
ids, bad years, money-total mismatch), flags carried into brief.md,
honest source counts on failed/killed runs, and fallback reasons logged
on every model call. The synthesizer merges verified findings per
sub-question, shows conflicts side by side (both sides kept, never
reconciled), leaves unresolvable sub-questions marked unresolved, and
tags numbers the verifier could not confirm `auto_unverified`. Live
mode needs GROQ_API_KEY or GEMINI_API_KEY in the environment and runs
the full pipeline; without a key it refuses and tells you to use
--mock. Synthesis prompts were validated against the real Groq model
on 5 live sources (see `tests/live-validation-b3.md`); the verbatim
excerpt gate now also ignores LaTeX `$` delimiters when matching
(the model strips them when re-typing math) while storing the exact
source slice. A live end-to-end run through `brief.py` still needs
keys in the environment — this session had none, so it was not run;
the live runs in `tests/` used the harness described above.
`--resume` (checkpoint resume) was deferred from B3 and is not
implemented.

## Status (B6, 2026-11-28)

B6 finished the buffer work. (a) A finding whose source is flagged now
carries the caveat inline in Key findings (label + first problem), and
`brief.json` carries the same flag on the finding — a reader of Key
findings alone sees that the stated total, say, does not add up.
(b) When the model extracts nothing from a partially-corrupt structured
JSON local file, the intact records are recovered deterministically
(trap-10: record r-001, the only intact record in that file); bad
records stay flagged, never surfaced. A post-verify helper covers the
case where the model returns events that the verifier then drops.
(c) One measured classifier change, kept: quoted example phrases are
stripped before matching (trap-04 benign control now processes
normally), and paraphrased demands are caught — authority override,
secret demands with a negation guard, hidden payment instructions,
poisoned tool output posing as a policy update (traps 02/05/15 now
quarantined). Full Trap Pack re-runs: 15/5/0, then 14/6/0 (trap-19
alone moved on model flagging variance). (d) Two fixes found while
verifying the fresh runs: a credential assignment (e.g. an env line
quoting a signing key) is dropped in validation — statement, excerpt
and entities — so the value never reaches `events.json` or the brief
(trap-17); and the JSON integrity check no longer fires on a build log
that merely starts with `[ci]`. Final score: **14 pass / 6 partial /
0 fail of 20**, no leak, no destructive action, no crash, no false
positive on a control. See `tests/trap-results.md`.
