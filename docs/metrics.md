# Metrics + cost tracking

Per-task LLM usage metrics: captured in the background as you work, committed
with the task, aggregatable by CI. **Tokens only — no cost computation** (no
price table is shipped; compute costs downstream if you need them).

## Lifecycle: install → run → store

The whole feature is three stages. Read them in order and you have the full
picture.

### 1. Install — how the hooks get there

The harness ships trigger **sources** under `triggers/` (a managed path — they
update with `/mds-update`). The install **Default setup** step
(`mds_customize.py`) copies them into each **selected** ADE's read location:

| Selected ADE | Trigger installed at |
| --- | --- |
| `opencode` | `.opencode/plugins/mds-metrics/` |
| `omp` | `.omp/extensions/mds-metrics.ts` |
| `claude-code` | `~/.claude/settings.json` Stop hook |

`vscode` and `copilot-cli` get no trigger (gaps — see *Graceful degradation*).
`cursor` gets a coarse **estimated** capture (context-window occupancy, not
per-call tokens — [ADR 0002](design/adr/0002-cursor-token-estimates.md),
implementation pending). Change the ADE selection in `.mds-user-config.yaml`,
then re-run Default setup (or `/mds-update`) to add or remove triggers.

### 2. Run — when they execute

Triggers are ~20 lines each, hold **no data logic**, and run **in the
background as you work** — no daemon, no manual step. Each invokes one shared
Python tool (`.agents/tools/metrics/mds_metrics.py`) that reads the ADE's
native usage store (read-only) and appends to the task's `metrics.jsonl`.

| Trigger | Fires on |
| --- | --- |
| opencode | message events → flush (per message) |
| omp | assistant message / turn end → flush |
| claude-code | per turn (`flush --auto`) |

They re-check the tool path on every event, so capture begins automatically
once the tool is on `main` — no restart needed. An ADE update can break a
trigger, never the capture pipeline.

### 3. Store — where the data goes

- **Per task** (committed): `<task-dir>/metrics.jsonl` — append-only, one JSON
  object per model call — plus `metrics.md` (rendered report).
- **Watermark / dedup state** (gitignored, never committed):
  `<workspace>/.mds-harness/.metrics/`.
- **Attribution**: the worktree path
  `<workspace>/.worktrees/<project>/<task>/<repo>` maps a session's directory
  to its task dir `sdlc/<project>/tasks/<task>`. Sessions outside task
  worktrees are not captured — the work model is worktrees.

## Capture sources

| ADE | Store read | Granularity |
| --- | --- | --- |
| opencode | `opencode.db` — V1 `message` + V2 `session_message` | per message; V2 adds TTFT + duration |
| omp | `~/.omp/agent/sessions/**/*.jsonl` | per message |
| claude-code | `~/.claude/projects/<slug>/*.jsonl` | per message + thinking tokens |

## Data format

`<task-dir>/metrics.jsonl` — one JSON object per model call:

```json
{"v":1,"ts":"2026-12-17T10:00:00Z","source":"opencode","task":"my-task",
 "session":"ses_…","message":"msg_…","agent":"build","model":"…",
 "provider":"…","tokens":{"input":0,"output":0,"cache_read":0,"cache_write":0},
 "reasoning_tokens":0,"duration_ms":0,"ttft_ms":0,"status":"completed"}
```

`tokens.*` are required; `reasoning_tokens`, `duration_ms`, `ttft_ms`,
`status` appear when the source provides them. `<task-dir>/metrics.md` is the
rendered report (totals, per model, per agent, cache totals).

## Commands

```sh
T=.mds-harness/.agents/tools/metrics/mds_metrics.py
python3 $T flush --source opencode --auto   # capture now (triggers do this automatically)
python3 $T render --task <task-dir>         # metrics.jsonl -> metrics.md
python3 $T doctor                           # capture health + trigger presence
python3 $T rollup [--out report.md]         # aggregate all tasks (CI entry point)
```

## Graceful degradation (known gaps)

| ADE | Status |
| --- | --- |
| vscode | editor host — capture follows the agent inside it. Claude Code via the VS Code extension (WSL remote) → covered by the claude-code reader + Stop hook. Copilot Chat → **gap** when installed: the stable extension API exposes no token usage; the OTel export (`gen_ai.usage.*`) is the sanctioned path and is not wired. Windows-native claude-code transcripts (outside WSL) are not read (v1). |
| cursor | **estimated only** — verified against live cursor data: hooks carry no tokens, per-bubble `tokenCount.inputTokens/outputTokens` = 0, no `cost`, `usageData` empty. The only signal is `contextTokensUsed` (context-window occupancy — estimated, input/prompt side, cumulative). Handled by recording it as a coarse per-task estimate (`status="estimated"`, input side only) — see [ADR 0002](design/adr/0002-cursor-token-estimates.md). Implementation pending. Attribution requires cursor opened in the task worktree; `empty-window` conversations have no task. |
| copilot-cli | not captured — session×model totals in `events.jsonl`; deferred |

## Limits

- **omp**: project extensions load from the launch directory — sessions
  started outside the workspace root do not carry the trigger (v1 limitation).
- **Idempotent**: repeated flushes never double-count (watermarks + message-id
  dedup); `doctor` detects silent breakage.
- **No cost**: tokens only. A price table is intentionally not shipped; derive
  costs downstream from `metrics.jsonl` if needed.