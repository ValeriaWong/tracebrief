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

Input JSON: `topic`, `sources` (arXiv ID / DOI / Semantic Scholar ID, or
a video subtitle file), `budget` (default 30 minutes / 60 calls / 120k
tokens, enforced in code). See `fixtures/run-input.example.json`.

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

## Status (B2, 2026-11-28)

Scaffold + Fetcher (arXiv / Semantic Scholar / OpenAlex fallback) +
model-based Extractor + full Verifier + mock mode + kill switch + live
monitor + trace. Live mode needs GROQ_API_KEY or GEMINI_API_KEY in the
environment and runs the full pipeline; without a key it refuses and
tells you to use --mock. The synthesizer's conflict handling arrives in
B3; a live-mode run in B2 extracts and verifies, and merges findings
with the B1 renderer (conflicts listed, not yet compared). Extraction
prompts were validated against the real Groq and Gemini models on 3
live papers (see `tests/live-validation-b2.md`); the verbatim excerpt
gate normalizes Unicode dash/quote variants and stores the exact
source slice. A live end-to-end run through `brief.py` still needs
keys in the environment — this session had none, so it was not run.
