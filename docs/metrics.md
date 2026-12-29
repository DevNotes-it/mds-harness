# Metrics + cost tracking

Per-task LLM usage metrics: captured in the background as you work and committed
with the task. **Tokens only — no cost computation** (no price table is shipped;
compute costs downstream if you need them). CI runs fixture tests; live rollup
is run against a checkout containing task artifacts.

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
`cursor` has a coarse **estimated** capture design (context-window occupancy,
not per-call tokens — [ADR 0002](design/adr/0002-cursor-token-estimates.md));
its reader is implementation-pending. Change the ADE selection in
`.mds-user-config.yaml`, then re-run Default setup (or `/mds-update`) to add or
remove triggers.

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

## How token usage is retrieved per ADE

The shared tool (`.agents/tools/metrics/mds_metrics.py`) reads each ADE's
native usage store **read-only** — no interception, no daemon. Per ADE:

| ADE | Store (read-only) | What is read per model call | Per-model split? |
| --- | --- | --- | --- |
| opencode | `opencode.db` — V1 `message` + V2 `session_message` (SQLite) | `tokens {input, output, reasoning, cache{read, write}}`, `modelID`, `providerID`, `agent`; V2 `time.firstToken` → TTFT, `time` → duration | ✅ yes |
| omp | `~/.omp/agent/sessions/**/*.jsonl` (or `omp stats -j`) | assistant `message.usage {input, output, cacheRead, cacheWrite, totalTokens}`, `model`, `provider`/`api` | ✅ yes |
| claude-code | `~/.claude/projects/<slug>/*.jsonl` (transcripts) | assistant `message.usage {input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens}`, `output_tokens_details.thinking_tokens`, `model` | ✅ yes |
| cursor | `state.vscdb` → `cursorDiskKV` → `composerData:<id>` → `contextTokensUsed` | context-window occupancy only (estimated, input/prompt side, cumulative) — no per-call tokens, no model split | ❌ estimate only (ADR 0002) |
| copilot-cli | not implemented | ADR 0003 records the native SQLite reader design; no capture yet | — |
| vscode | none — the stable extension API exposes no token usage | — | ❌ gap |

Reads are incremental (watermarks + message-id dedup). opencode watermarks are
scoped by database and task worktree; legacy database-global watermarks are
ignored after upgrade, while existing message IDs prevent duplicate entries.
`doctor` reports store/trigger presence and capture counts, but does not prove
end-to-end capture. opencode / omp / claude-code give true per-call tokens;
cursor is ADR-only; the copilot-cli reader is pending; vscode is a gap.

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
python3 $T rollup --repo <team-harness-checkout> [--out report.md]
```

`rollup` scans `<repo>/sdlc/*/tasks/*/metrics.jsonl`; point `--repo` at the
checkout containing the task artifacts.

## Automated verification

The metrics branch includes fixture-only GitHub Actions checks in
`.github/workflows/metrics.yml`. They run locally with:

```sh
python3 .agents/tools/metrics/mds_metrics_test.py
python3 .agents/tools/customize/mds_customize_test.py
```

The fixtures cover reader attribution, deduplication, task-scoped opencode
watermarks, partial lines, rendering, rollup, and trigger materialization. Live
ADE stores are intentionally not used by CI.

## Task-close token summary (plan)

At `/mds-close-work`, the task's captured tokens are summed into **one summary
with per-model granularity**.

**Granularity — per model where the source allows:**

| Source | Per-model split |
| --- | --- |
| opencode / omp / claude-code | ✅ full — per-call `model` + `provider` + `tokens{input, output, cache_read, cache_write}` + `reasoning_tokens` |
| cursor | ❌ coarse estimate only — `contextTokensUsed` has no model split (one estimated line, input side) |
| copilot-cli | ✅ per-session × model totals — deferred |
| vscode | ❌ not captured |

**How (planned):**

1. `/mds-close-work` runs `mds_metrics.py render --task <task-dir>` before
   flipping the task status — the committed `metrics.md` carries the per-model
   / per-agent / per-source breakdown + totals. `render` already does this.
2. A compact one-line total (e.g. `1.2M in / 340K out across 4 models,
   1 estimated session`) is appended to the task definition's close notes.

**Status:** `render` exists and produces the per-model breakdown; the
`/mds-close-work` integration + the compact total line are **planned** (not
yet wired). Tracked in `.memory/implementation-plan.md`.

## Graceful degradation (known gaps)

| ADE | Status |
| --- | --- |
| vscode | editor host — capture follows the agent inside it. Claude Code via the VS Code extension (WSL remote) → covered by the claude-code reader + Stop hook. Copilot Chat → **gap** when installed: the stable extension API exposes no token usage; the OTel export (`gen_ai.usage.*`) is the sanctioned path and is not wired. Windows-native claude-code transcripts (outside WSL) are not read (v1). |
| cursor | **estimated only** — verified against live cursor data: hooks carry no tokens, per-bubble `tokenCount.inputTokens/outputTokens` = 0, no `cost`, `usageData` empty. The only signal is `contextTokensUsed` (context-window occupancy — estimated, input/prompt side, cumulative). Handled by recording it as a coarse per-task estimate (`status="estimated"`, input side only) — see [ADR 0002](design/adr/0002-cursor-token-estimates.md). Implementation pending. Attribution requires cursor opened in the task worktree; `empty-window` conversations have no task. |
| copilot-cli | not captured — ADR 0003 records the native SQLite reader design; implementation pending |

## Limits

- **omp**: project extensions load from the launch directory — sessions
  started outside the workspace root do not carry the trigger (v1 limitation).
- **Idempotent**: repeated flushes never double-count (watermarks + message-id
  dedup); `doctor` detects silent breakage.
- **No cost**: tokens only. A price table is intentionally not shipped; derive
  costs downstream from `metrics.jsonl` if needed.