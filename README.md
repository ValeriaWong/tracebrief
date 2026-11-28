# TraceBrief

Give TraceBrief a research topic and a list of sources. It fetches them,
extracts structured findings, and produces a briefing where every claim
cites a fetched excerpt — unattended. What it could not fetch is reported
as not fetched, never as non-existent. Conflicts are shown side by side,
never reconciled. Every run leaves a trace.

Built for the Agentware AI Agent Hackathon 2026, Track 3 Research & Study.

## Run it (15 minutes, no key needed)

```sh
git clone https://github.com/ValeriaWong/tracebrief.git
cd tracebrief
cp .env.example .env        # leave empty: empty means mock mode
python3 brief.py --mock     # fixtures only, zero cost, zero network
```

`brief --mock` runs the whole pipeline on the bundled fixtures and writes
`traces/<run_id>/brief.md`. With a key in `.env`, drop `--mock` to run
against real sources:

```sh
python3 brief.py --input my-run.json
```

Input JSON: `topic`, `sources` (arXiv ID / DOI / Semantic Scholar ID, a
YouTube link, a local subtitle file, or a local text file), `budget`
(default 30 minutes / 60 calls / 120k tokens, enforced in code). See
`fixtures/run-input.example.json`.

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

## Cost of a test run

- Mock mode: $0, zero model calls.
- Real mode, one standard run (1 topic + 6 papers + 2 videos): about
  59k tokens, $0 inside the free tiers (Groq 200k tokens/day,
  Gemini Flash-Lite 500 requests/day). See `AGENT.md` for the model
  choice and fallbacks.

## What a run leaves behind

`traces/<run_id>/`: `manifest.json`, `calls.jsonl`, `sources.json`,
`events.json`, `brief.md`, `brief.json`, `ledger.jsonl`, `status.json`,
`plan.json`. A killed or budget-stopped run still writes a partial brief.

## Kill switch

One action stops everything, immediately, mid-run: create a file named
`KILL` in the run directory or the repo root, or send SIGINT/SIGTERM.
Pending tool calls are cancelled, not finished. See `SAFETY.md`.

## Status (B3, 2026-11-28)

Scaffold + Fetcher (arXiv / Semantic Scholar / OpenAlex fallback,
YouTube subtitles, local files) + model-based Extractor + full Verifier
+ Synthesizer + Guardrails on all inputs + mock mode + kill switch +
live monitor + trace. The synthesizer merges verified findings per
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
keys in the environment — this session had none, so it was not run.
`--resume` (checkpoint resume) was deferred from B3 and is not
implemented; it is a candidate for B4.
