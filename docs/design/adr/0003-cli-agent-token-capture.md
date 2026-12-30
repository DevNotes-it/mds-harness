# 0003: CLI agent token capture — grok, copilot-cli, claude-code

| Field      | Value                          |
| ---------- | ------------------------------ |
| Status     | Accepted                       |
| Date       | 2026-12-23                     |
| Decided by | Dariusz Luber                  |
| Scope      | Metrics feature — grok CLI, copilot-cli, claude-code token capture |

## Context

The metrics feature captures per-task LLM token usage. Three CLI agents need
support: **grok CLI** (`grok`, data in `~/.grok/`), **copilot-cli**
(`copilot`, data in `~/.copilot/`), and **claude-code** (`claude`, data in
`~/.claude/`). The readers use persisted data where it is available; no daemon,
receiver, or model inference is involved. grok TUI and headless sessions both
persist `turn_completed` usage in `updates.jsonl`; the reader attributes only
sessions whose native `cwd` matches the requested task worktree.

## Decision

Read tokens from each CLI's native store (read-only), attribute via `cwd`:

### claude-code — `~/.claude/projects/<slug>/*.jsonl` (transcripts)

Per-assistant-message `message.usage`: `input_tokens`, `output_tokens`,
`cache_read_input_tokens`, `cache_creation_input_tokens`,
`output_tokens_details.thinking_tokens`, `model`. Transcripts replay
duplicate message entries, so reads are deduped by message `id` (last
occurrence wins). Already implemented as `read_claude` in PR #5; attribution
via project slug → worktree path.

### copilot-cli — `~/.copilot/session-store.db` → `assistant_usage_events`

Per-request rows: `input_tokens`, `output_tokens`, `cache_read_tokens`,
`cache_write_tokens`, `reasoning_tokens`, `total_nano_aiu`,
`time_to_first_token_ms`, `output_ttft_ms`, `inter_token_latency_ms`, `model`,
`finish_reason`, `duration_ms`, `session_id`, `turn_index`, `agent_id`.
Attribution: `sessions` table → `cwd`, `repository`, `branch`. A row with a
missing `cwd` blocks only the watermark advance, not later attributable rows;
when late attribution arrives, the row is revisited and deduplicated. Native
timestamps are normalized to UTC ISO 8601.
Always persisted — no env var, no backfill gap.
(Alternative: `COPILOT_OTEL_FILE_EXPORTER_PATH` OTel file exporter — opt-in,
no backfill; the SQLite table is preferred. Exporter verified 2026-12-23:
emits `type:"metric"` records `gen_ai.client.inference.usage.*` with
`dataPoints[].value` + `gen_ai.response.model` attribute.)

### grok CLI — `~/.grok/sessions/<cwd-encoded>/<session-id>/`

- **TUI / interactive — implemented and fixture-tested** — per-**turn** totals:
  - `usage.json` — session ledger (rewritten each turn): `inputTokens`,
    `outputTokens`, `cachedReadTokens`, `cacheCreationTokens`,
    `reasoningTokens`, `totalTokens`, `modelCalls`, `costUsdTicks`,
    `turnCount`, `primaryModelId`, `modelUsage` (per-model breakdown).
  - `updates.jsonl` — append-only `turn_completed` lines carrying per-turn
    `usage`; per-model `modelCalls` is preserved as optional `model_calls`.
- **Headless — implemented and fixture-tested** — persisted `updates.jsonl`
  contains the same `turn_completed` records and per-model `usage.modelUsage`
  used by the TUI reader. `summary.json` identifies headless sessions, but is
  not required for usage parsing. The stream-only `type:usage` records are not
  a source for this reader. Attribution uses the `cwd` encoded in the session
  directory path; a session whose `cwd` is only a parent workspace is not
  guessed into a nested task worktree.

## Rejected: Claude Code per-turn Stop-hook logger (`~/.claude/hooks/log-metrics.sh`)

A **Claude Code** `Stop` hook — a pure Claude Code artifact (registered in
`~/.claude/settings.json`, fires on Claude Code's `Stop` event, mines Claude
Code transcripts). It was *authored by* Grok CLI during a 2026-12-23 setup
session, but it has nothing to do with Grok CLI at runtime. It appends the
last assistant message's usage to `~/.claude/metrics.jsonl`, and is
**rejected** because:

- **Undercounts badly.** The `Stop` hook fires once per user *turn*, and the
  script's `tail -n1` records only the *final* model call of each turn —
  dropping every intermediate tool-loop call. Verified against a real
  transcript (`1f87b06a…`, 10 unique model calls): the hook captured
  in=42 / out=365 vs. the true in=5800 / out=5680 — **0.7% of input tokens**.
- **Orphaned output.** It writes to `~/.claude/metrics.jsonl`, not the
  per-task `<task-dir>/metrics.jsonl` the metrics pipeline reads.
- **Redundant.** The `read_claude` transcript reader (PR #5) plus the
  Default-setup `Stop`-hook trigger already cover claude-code correctly.

Two rewrites followed. The first added per-session line-offset tracking so
every model call in a turn is logged (fixing the 0.7% undercount) but did not
dedup — and Claude Code replays duplicate assistant lines (same `message.id` +
identical `usage`, different `uuid`/`timestamp`), so it **over-counted ~2.3×**
(verified: 14,889 / 18,083 vs. the correct 6,377 / 9,431). The second added a
persistent per-session seen-set (keyed on `message.id`, content-hash fallback
for null ids) that dedups correctly — **verified exact** (4 entries /
in=670 / out=280 on a synthetic duplicate transcript; idempotent on re-run). A
final hardening serializes each session's offset/seen updates with `flock` and
stores a transcript device/inode/size/mtime/ctime signature, so parallel runs
cannot race and same-length or same-inode transcript replacements are re-read.

A snapshot of the final hook + its config + the verification is kept at
[`poc/claude-code-stop-hook/`](../../../poc/claude-code-stop-hook/). Even
correct, it is still **not adopted**: it writes to an orphaned global
`~/.claude/metrics.jsonl` (not the per-task file) and is not task-scoped. The
production `read_claude` reader (PR #5) dedups by `message_id` and attributes
to tasks via the worktree convention; it remains the path to use.

## Granularity

| ADE | Granularity | Source |
| --- | --- | --- |
| claude-code | per model call | transcript `message.usage` (deduped by message id) |
| copilot-cli | per model call | `assistant_usage_events` |
| grok CLI (TUI) | per user turn | `usage.json` / `updates.jsonl` |
| grok CLI (headless) | per user turn | persisted `updates.jsonl` `turn_completed` / `usage.modelUsage` |

## Limitations

- **grok CLI TUI and headless**: persisted per-turn totals only in
  `updates.jsonl`; per-round counts are available only through the
  `streaming-json` stream. No setting enables the per-round stream in a TUI
  session.
- **grok CLI**: `grok usage` reports plan/billing usage, **not** session
  tokens; Stop hooks receive no token counts; `events.jsonl` marks rounds
  (`loop_started` / `first_token`) without token counts.
- **copilot-cli**: `assistant_usage_events` is preferred (always persisted);
  the OTel file exporter is opt-in and does not backfill.
- **claude-code**: `<synthetic>` zero-token assistant entries appear in
  transcripts; the reader may emit zero-token rows for them (harmless for
  totals, minor noise).

## Verification (real data, 2026-12-23)

- claude-code `read_claude` reader: 10 entries, in=5800 out=5680 — exact
  match to deduped transcript ground truth.
- claude-code `log-metrics.sh` Stop hook: in=42 out=365 — 0.7% of input
  tokens (rejected, see above).
- copilot-cli `assistant_usage_events`: `gpt-6-luna` input=203042 output=601
  cache_read=200376 reasoning=239 ttft=2666ms finish=tool_calls.
- copilot-cli OTel exporter (`COPILOT_OTEL_FILE_EXPORTER_PATH`, headless
  `copilot -p`): input=28706 output=8 cache_read=16964 cache_write=11738,
  model `claude-sonnet-5-5` — 69 spans incl. `gen_ai.client.inference.usage.*`.
- grok CLI `usage.json`: `grok-4.7` inputTokens=814954 outputTokens=10451
  cachedReadTokens=733184 reasoningTokens=6741 modelCalls=15 turnCount=2.
- grok CLI headless `streaming-json`: `type:usage` lines with
  `input_tokens` / `output_tokens` / `cache_read_input_tokens` /
  `reasoning_tokens` per model round.
- grok CLI headless persistence: a live session's `updates.jsonl`
  `turn_completed` record agreed with `usage.json` (input=16338, output=403,
  cache-read=8576, reasoning=400, one model call). Synthetic fixtures cover
  task-worktree attribution, repeat-flush deduplication, and rejection of a
  parent-workspace `cwd`; they do not prove attribution for that live session.

## Consequences

- The designs are **readers** (read persisted stores + attribute via `cwd`),
  like claude-code — no triggers, no daemon, no receiver.
- grok CLI TUI and headless capture are per-turn and labelled accordingly.
  Headless capture reads persisted `turn_completed` updates, not the optional
  streaming-only usage event; task attribution remains cwd-based.
- claude-code uses the existing `read_claude` transcript reader (PR #5); a
  per-turn Stop-hook logger is **not** added (it undercounts and is
  orphaned).
- **Integration status (2026-12-30):** claude-code, copilot-cli, and grok
  TUI/headless readers are implemented in `mds_metrics.py` and covered by
  synthetic fixtures. Claude duplicate message IDs are reconciled
  last-occurrence-wins, including a corrected usage replay after an earlier
  flush. copilot-cli fully re-reads its task-scoped rows so database
  replacement and rowid reuse cannot strand new usage; grok uses
  per-worktree consumed-byte hashes and per-model `turn_completed` entries.
  Corrupt SQLite stores fail closed rather than crashing or silently producing
  an empty report. Fixture success does not establish live task attribution.
  VS Code Insiders Copilot Chat is covered separately by ADR 0005; stable VS
  Code remains a gap.
