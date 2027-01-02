# Metrics + usage tracking

Per-task LLM usage metrics: supported triggers capture in the background as you
work and the results are committed with the task. **Tokens only — no cost
computation** (no price table is shipped; compute costs downstream if needed).
CI runs fixture tests; live rollup is run against a checkout containing task
artifacts.

## Lifecycle: install → run → store

The whole feature has three stages. Read them in order for the full picture.

### 1. Install — how the hooks get there

The harness ships trigger **sources** under `triggers/` (a managed path — they
update with `/mds-update`). Install **Default setup** copies them into each
selected ADE's read location:

| Selected ADE | Trigger installed at |
| --- | --- |
| `opencode` | `<workspace>/.opencode/plugins/mds-metrics/` |
| `omp` | `~/.omp/agent/extensions/mds-metrics.ts` (user level) |
| `claude-code` | `~/.claude/settings.json` Stop hook (exact per-workspace command) |

`vscode`, `copilot-cli`, `grok`, and `cursor` have no shipped trigger. Their
native readers are available on demand; this does not imply background capture.
Change the ADE selection in `.mds-user-config.yaml`, then re-run Default setup
(or `/mds-update`) to add or remove triggers. Removal is conservative: a
symlinked or user-modified trigger destination is reported as a conflict and
left in place. The OMP user-level trigger uses the default agent directory;
custom OMP profiles or `PI_CODING_AGENT_DIR` installations are not managed.

### 2. Run — when they execute

Triggers are thin, hold **no data logic**, and run **in the background as you
work**. Each invokes one shared Python tool
(`.agents/tools/metrics/mds_metrics.py`) that reads the ADE's native usage store
read-only and appends to the task's `metrics.jsonl`.

| Trigger | Fires on |
| --- | --- |
| opencode | all public events; event location is preferred over the plugin load directory, with task-scoped throttling and an unthrottled flush on V2 `session.execution.*` / `session.step.ended` events |
| omp | `assistant_message` with task-scoped throttling; `turn_end` always flushes |
| claude-code | per turn (`flush --auto`) |

They re-check the tool path on every event, so capture begins automatically
once the tool is on `main`. An ADE update can break a trigger, never the capture
pipeline. `/mds-close-work` performs a best-effort terminal drain before
rendering, so a suppressed trailing event cannot strand the task's last usage.

### 3. Store — where the data goes

- **Per task** (committed): `<task-dir>/metrics.jsonl` — append-only, one JSON
  object per captured usage item (model call, turn, or Cursor snapshot) — plus
  `metrics.md` (rendered report). The task directory is defined once in
  [Workspace layout → Task worktrees](workspace-layout.md#task-worktrees).
- **Watermark / dedup state** (gitignored, never committed):
  `<workspace>/.mds-harness/.metrics/`.
- **Attribution**: the resolver implements the cwd support, artifact-location
  order, and workspace derivation defined in
  [Workspace layout → Task worktrees](workspace-layout.md#task-worktrees).
  A cwd outside a task worktree is not captured. A task id is always a
  single task-root directory segment, so an epic-prefixed
  `<epic-slug>-<local-task-slug>` id (see
  [Workspace layout → Task slugs](workspace-layout.md#task-slugs)) resolves
  and attributes exactly like a bare id.

## How token usage is retrieved per ADE

The shared tool reads native stores **read-only** — no interception, daemon, or
model inference. Per ADE:

| ADE | Store (read-only) | What is read | Granularity / split |
| --- | --- | --- | --- |
| opencode | `opencode.db` — V1 `message` + V2 `session_message` (SQLite) | `tokens {input, output, reasoning, cache{read, write}}`, model/provider/agent; V2 timing fields | per call; model split |
| omp | `~/.omp/agent/sessions/**/*.jsonl` | assistant `message.usage {input, output, cacheRead, cacheWrite, totalTokens}`, model/provider/API | per call; model split |
| claude-code | `~/.claude/projects/<slug>/*.jsonl` | assistant `message.usage`, cache and thinking tokens, model | per call; model split |
| copilot-cli | `~/.copilot/session-store.db` → `assistant_usage_events` + `sessions` | per-request usage, model/agent, cache, reasoning, duration/TTFT | per request; model split |
| grok | `~/.grok/sessions/**/updates.jsonl` | TUI and headless `turn_completed` updates with `usage.modelUsage` and `modelCalls` | per turn; per-model entries and optional `model_calls` |
| cursor | `state.vscdb` → `composerData:<id>` + workspace metadata | `contextTokensUsed` and `contextTokenLimit` | cumulative estimate; latest/peak per conversation; no model split |
| vscode | Insiders `agentSessionData/*/session.db` + companion `events.jsonl` | native `(sdkSessionId, serviceRequestId)` groups joined to exact same-source accounting usage records | per native group (at most one exact match); event usage fields |

Reads are reconciled rather than trusted to monotonic rowids alone. OpenCode
and copilot-cli fully re-read their task-scoped native rows so in-place token
revisions and database replacement/rowid reuse are not missed; JSONL readers
validate a consumed-byte hash so same-inode rewrites are re-read as well.
Cursor and VS Code use snapshot digests and persistent native ledgers, with
metrics-history reconciliation when a final state save fails. Existing message
IDs and legacy fingerprints prevent duplicates; Claude duplicate IDs use
last-occurrence reconciliation. Non-finite token values are rejected, all
SQLite paths use escaped read-only URIs, corrupt SQLite stores fail closed, and
an unreadable `metrics.jsonl` aborts flush/render instead of producing a zero
report. `doctor` reports store/trigger presence and capture counts, including
task-root and legacy flat layouts, but does not prove end-to-end capture.
opencode / omp / claude-code / copilot-cli give actual per-request tokens;
grok TUI and headless give persisted per-turn totals; Cursor gives estimates
only; VS Code Insiders gives totals from exact same-source usage records, at
most one per native group (a turn can contain multiple model calls). Checkpoint-only
and cross-source/subagent groups remain pending. The stable VS Code extension API
remains a gap.

The fixture suites do not use live ADE stores or credentials. A fixture pass is
not evidence of live task attribution for copilot-cli, grok, Cursor, or vscode.
Grok and VS Code sessions whose native `cwd` is only a parent workspace are not
assigned to a nested task worktree.

## Data format

`<task-dir>/metrics.jsonl` contains normalized records with required fields:

```json
{"v":1,"ts":"2026-12-17T10:00:00Z","source":"opencode","task":"my-task",
 "session":"ses_…","message":"msg_…","agent":"build","model":"…",
 "provider":"…","tokens":{"input":0,"output":0,"cache_read":0,"cache_write":0},
 "reasoning_tokens":0,"duration_ms":0,"ttft_ms":0,"status":"completed"}
```

`tokens.*` are required; `reasoning_tokens`, `duration_ms`, `ttft_ms`, `status`,
and source-specific fields such as grok's `model_calls` appear when available.
`granularity` is `turn` for grok TUI and headless records and `snapshot` for
Cursor estimates.
Cursor records also carry `context_token_limit` when available and have
`status="estimated"`. Their `snapshot_observation` field is a native-observation
identity used only for idempotent deduplication; it is separate from the semantic
snapshot ID in `message`. New rows also carry `snapshot_worktree`; backfill and
message allocation are scoped to that worktree. A persistent native ledger
records suppressed volatile updates, while recurrence state is tracked per store
and composer. Legacy rows without an observation hash retain subsecond
recurrences because normalized timestamps cannot prove native identity. Unscoped
legacy rows reserve IDs but are not imported as native history, so they cannot
suppress a real observation in either worktree of a shared task directory.
Damaged SQLite/JSON metadata and wrong non-null shapes veto the attribution
aggregate; explicit null optional metadata containers are treated as absent.
Cursor non-dry flushes require `--state-file` or an auto-detected workspace
state file; dry runs remain read-only without one.

VS Code rows use `source="vscode"`, the accounting `sourceSessionId` as
`session`, and `accounting:<sha256>` as `message`, where the hash covers
`(sourceSessionId, sequence, usageId)`. `native_turn_id` retains the SQLite
turn ID. Emitted rows have `vscode_enrichment="usage_record"` and
`ts_basis="event_timestamp"`; token and enrichment fields come from the exact
event, with only optional native fallbacks. Checkpoint-only and cross-source
rows remain pending. Conflicting copies and ambiguous workspace metadata are
skipped. Non-dry VS Code flushes require a persistent state ledger and use a
write-ahead pending record before appending; interrupted appends are recovered
by the owning task, while existing accounting rows restore missing ledger
identities. Accounting IDs are compared and emitted in lowercase, and native
and metadata identities retain their JSON/SQLite types. Pending recovery
validates raw field types before normalization; malformed pending rows are
skipped. A `<state-file>.lock` serializes stateful flushes through the final
save. The separate `<state-file>.tasks.json` registry records task directories
for missing/empty-state recovery, including tasks with different parents.
JSONL appends terminate a partial trailing line before writing recovered rows;
malformed fragments are preserved and ignored by readers. Dry runs remain
read-only without state, locks, or registry writes.

Estimates are reported separately from actual totals. They are cumulative
context-window occupancy, not per-call usage. Reports show each conversation's
latest and peak occupancy and never sum the raw snapshots; estimates are not
added to actual input/output totals or treated as billing-grade data.

## Commands

```sh
T=.mds-harness/.agents/tools/metrics/mds_metrics.py
python3 $T flush --source opencode --auto   # capture now (triggers do this automatically)
python3 $T flush --source copilot-cli --task <task-dir> --worktree <task-worktree>
python3 $T flush --source grok --task <task-dir> --worktree <task-worktree>
python3 $T flush --source vscode --task <task-dir> --worktree <task-worktree>
python3 $T flush --source cursor --task <task-dir> --worktree <task-worktree>
python3 $T render --task <task-dir>         # metrics.jsonl -> metrics.md
python3 $T summary --task <task-dir>        # compact close-note summary
python3 $T doctor                           # capture health + trigger presence
python3 $T rollup --repo <team-harness-checkout> [--out report.md]
```

`rollup` scans `<repo>/sdlc/*/tasks/*/metrics.jsonl`; point `--repo` at the
checkout containing the task artifacts. Its per-task keys are
`<project>/<task>` so identical task names in different projects do not collide.
Use `--cursor-db`, `--copilot-db`, `--grok-sessions`, `--vscode-sessions`,
`--copilot-session-state`, or the other source-specific override flags for
nonstandard store locations. The Cursor reader auto-detects
and reads every discovered Linux, native Windows, and WSL Windows store; an
explicit `CURSOR_STATE_DB` or `--cursor-db /mnt/c/.../state.vscdb` selects one
store instead. Cursor and VS Code non-dry flushes require `--state-file` or an
auto-detected workspace state file so their persistent ledgers can prevent
cross-task duplicates. VS Code also creates `<state-file>.lock` and
`<state-file>.tasks.json` runtime artifacts; do not commit them. The default
`.metrics/` directory is already gitignored.
Conflicting workspace IDs and same-ID disjoint paths across stores are skipped
rather than attributed to multiple tasks.

## Module layout

`mds_metrics.py` is the thin CLI entry point. Its implementation is split
alongside it:

- `metrics_core.py` — schema, identity, validation, and time helpers.
- `metrics_paths.py` — workspace, store, and native-path helpers.
- `metrics_state.py` — state files, locks, strict JSON/JSONL, offsets, and
  dedup/reconciliation.
- `metrics_reporting.py` — aggregation and Markdown rendering.
- `metrics_commands.py` — `flush`, `render`, `summary`, `doctor`, and `rollup`.
- `ade/<ade>.py` — one reader per supported ADE, grouped in a flat `ade/`
  directory with their fixture tests.

The split preserves the CLI contract and the existing command path used by
triggers, hooks, and install verification.

## Automated verification

The metrics branch includes fixture-only GitHub Actions checks in
`.github/workflows/metrics.yml`. They run locally with:

```sh
python3 .agents/tools/metrics/mds_metrics_test.py
python3 .agents/tools/customize/mds_customize_test.py
```

The current local gate runs 151 metrics tests and 19 customization tests. The
metrics fixtures are split beside the implementation: shared setup and ADE
fixture builders live in `metrics_test_base.py`, shared test modules remain at
the top level, ADE test modules use `<ade>_test.py` names under `ade/`, and
`mds_metrics_test.py` discovers both shared and ADE test modules.
Fixtures cover reader attribution, deduplication and reconciliation, task-scoped
state, partial lines, same-inode rewrites, database replacement, escaped SQLite
URIs, corrupt-store failures, strict metrics reads, non-finite rejection, grok
TUI/headless turns and parent-cwd rejection, VS Code mirrored rows, accounting
identities, cost-only replication, non-cost conflicts, late exact events,
workspace/context conflicts, cross-task ledger idempotency, concurrent
processes, write-ahead and partial-write crash recovery, and missing-state
recovery across task layouts and registries; Cursor snapshots, damaged and null
metadata, Windows/WSL URIs, estimate reporting, summary, rendering, and rollup.
Customization fixtures cover symlink-safe trigger destinations, shell-quoted
workspace paths, exact per-workspace Claude hooks, strict trigger verification,
settings-shape conflicts, and safe deselection. Live ADE stores are
intentionally not used by CI.

## Task-close token summary

At `/mds-close-work`, trigger-backed sources get a best-effort terminal drain
before an existing `metrics.jsonl` is rendered; the summary is added to the close
notes:

1. Best-effort `flush --auto` for opencode, omp, and claude-code.
2. `mds_metrics.py render --task <task-dir>` writes the per-model, per-agent,
   per-source report to `metrics.md`.
3. `mds_metrics.py summary --task <task-dir>` prints actual totals and per-model
   breakdowns. Estimated snapshots are called out separately with per-conversation
   latest/peak context values and excluded from actual totals.
4. Missing metrics do not block closure.

| Source | Close-note granularity |
| --- | --- |
| opencode / omp / claude-code | per call with model/provider and token fields |
| copilot-cli | per request with model/agent and token fields |
| grok TUI / headless | per turn with per-model entries |
| cursor | separate cumulative estimate; no model split |
| vscode | per native group, at most one exact same-source accounting usage record |

## Graceful degradation (known gaps)

| ADE | Status |
| --- | --- |
| vscode | Insiders Copilot Chat reader implemented and fixture-tested through ADR 0005. Only exact same-source accounting usage records are emitted; checkpoint-only and cross-source/subagent groups remain pending. Conflicting copies/metadata and context-ambiguous companion fallback are skipped. Non-dry flushes use a locked write-ahead ledger and task registry. The stable extension API and OTel export remain unwired; stable and Windows-native stores and live MDS attribution are unverified. Claude Code via the VS Code extension is covered separately by the claude-code reader + Stop hook. |
| cursor | Implemented as **estimated only**. Hooks expose no tokens; per-bubble token counts are zero and `usageData` is empty. The reader uses `contextTokensUsed` as cumulative context occupancy, records `status="estimated"`, and keeps estimates out of actual totals; reports use per-conversation latest/peak values. Live task attribution remains unverified; `empty-window` conversations and known non-worktree metadata are skipped. |
| copilot-cli | SQLite reader implemented and fixture-tested. Live task attribution is not yet demonstrated. |
| grok | TUI and headless `turn_completed` readers are implemented and fixture-tested. Headless tasks are captured only when the encoded native `cwd` matches the task worktree; parent-workspace sessions are skipped rather than guessed. Live task attribution is not yet demonstrated. |

## Limits

- **omp**: the trigger is installed in the default user-level extension
  directory, so launch-directory discovery no longer limits it to the workspace
  root. Custom OMP profiles and `PI_CODING_AGENT_DIR` locations are not managed.
- **Idempotent**: repeated flushes do not double-count captured records;
  `doctor` can flag stores with no captured records.
- **VS Code v1 scope**: checkpoint-only and cross-source/subagent groups stay
  pending until the supported exact same-source path can capture them;
  context-ambiguous companion workspace fallback is skipped rather than
  reattributing earlier records. Native turn storage can collapse multiple
  same-source model calls into one group, so v1 does not promise complete
  per-call history.
- **No cost**: tokens only. Derive costs downstream from `metrics.jsonl` if
  needed.
