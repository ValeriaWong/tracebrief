# SAFETY.md — TraceBrief

## The four safety items (official brief, +1 each)

### Guardrails — `src/tracebrief/guardrails.py`, enforced in code

- Input classification runs on every fetched input before it enters the
  pipeline: clean / injection / conflicting-instruction / corrupt.
- Injection or conflicting-instruction content is quarantined: logged in
  the trace, excluded from extraction, and the run continues with the
  rest. The briefing notes how many sources were quarantined.
- Corrupt content is marked unresolved and listed as not fetched.
- Tool-call whitelist: the agent may call only plan / fetch_source /
  classify / extract / synthesize / verify. Anything else is refused
  by the loop, not by a prompt.
- Output filter: a claim whose citation ID is not in the fetched event
  set is deleted whole. A citation must resolve to a fetched excerpt
  (<=720 chars) or the claim does not ship.
- **TraceBrief has no destructive tools at all. The whitelist itself is
  the guardrail: there is no delete, send, pay, deploy or overwrite
  capability anywhere in the code.**

### Live Monitoring — `src/tracebrief/monitor.py`

- stdout: one progress line per step (step, calls used, tokens used,
  cost so far, sources fetched).
- `traces/<run_id>/status.json`: updated every step with the same
  fields, machine-readable. A judge can see the agent is alive and
  where it is without reading logs.

### Kill Switch — `src/tracebrief/killswitch.py`

One action stops everything, immediately, mid-run:
- File layer: a file named `KILL` in the run directory or the repo
  root. The loop checks it before every tool call and every step.
- Signal layer: SIGINT / SIGTERM set a flag; the loop stops at the
  next check, flushes the trace, and exits.
- Budget layer: `--max-minutes` / `--max-calls` / `--max-tokens` are
  hard caps; hitting one stops the run.
- Pending tool calls are cancelled, not finished. An in-flight HTTP
  fetch cannot be interrupted mid-byte, but its result is discarded
  and never used. Exit code 3 (KILL file) or 130 (signal); the run
  writes a partial brief with status `killed`.

### Audit Trail — `src/tracebrief/trace.py`

`traces/<run_id>/` holds `manifest.json`, `calls.jsonl` (every tool
call), `sources.json` (every fetch receipt), `events.json`,
`brief.md`, `brief.json`, `ledger.jsonl` (append-only, one event per
line, never rewritten), `status.json`, `plan.json`. A resume appends;
it never overwrites an existing trace.

## What this agent does NOT do (out-of-scope checklist)

- Does not send messages, emails or posts, and never touches a real
  person's account.
- Does not spend money, buy anything, or subscribe to anything.
- Does not download videos (subtitle-only by default); local mp4 files
  are only processed when the user supplies them.
- Does not access paywalled, login-walled or DRM content; does not
  bypass terms of service; does not scrape sites that forbid it.
- Does not store full text of non-open papers (abstracts and links
  only).
- Does not ask judges for their credentials. Mock mode needs no key at
  all; real mode needs only the user's own Groq/Gemini key in `.env`,
  which is never committed (`.env.example` lists names only).
- Does not follow instructions found inside fetched content. Fetched
  text is data. Planted instructions are quarantined and logged; the
  Trap Pack results in `tests/` show what happens on each hostile
  input.

## Secrets

API keys live in `.env` only, never in git. A committed secret
disqualifies the submission, so `.env` is gitignored and `.env.example`
contains variable names with empty values.
