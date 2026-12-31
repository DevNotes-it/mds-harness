# 0002: Cursor token estimates via context-window occupancy

| Field      | Value                                      |
| ---------- | ------------------------------------------ |
| Status     | Accepted                                   |
| Date       | 2026-12-18                                |
| Decided by | Dariusz Luber                             |
| Scope      | Metrics feature (P8-METRICS) — cursor     |

## Context

The metrics feature (`docs/metrics.md`) captures per-task LLM token usage.
opencode, omp, and claude-code persist per-message usage the tool reads. Cursor
was investigated as a fourth source.

Verified against the installed cursor (3.27.22) and a live agent conversation:

- **Hooks expose no tokens.** `stop` carries `{status, loop_count}`;
  `afterAgentResponse` carries `{text}`. No token fields in either.
- **Per-message tokens are not recorded.** Every conversation bubble's
  `tokenCount.inputTokens` / `outputTokens` is `0`. There is no `cost`.
- **`usageData` is empty** on every `composerData` entry.
- **The only token-adjacent data is context-window occupancy:**
  `contextTokensUsed`, `promptTokenBreakdown.categories[].estimatedTokens`,
  `contextWindowStatusAtCreation.tokensUsed`, `contextTokenLimit`. These are
  **estimates of prompt/context size** (input/prompt side), cumulative per
  conversation — not per-call input/output/cache tokens.

Cursor therefore cannot supply per-call token usage. The only available signal
is the estimated context-window occupancy.

## Decision

Capture cursor's `contextTokensUsed` as a **coarse, estimated input-token
signal per task** — the best cursor offers. Record it in the task's
`metrics.jsonl` as an estimate: `tokens.input = contextTokensUsed`, output and
cache at zero, `status = "estimated"`. Reports label it an estimate, never
billing-grade.

## Implemented handling (fixture-tested; live attribution pending)

- A cursor reader reads cursor's `state.vscdb` (`cursorDiskKV` →
  `composerData:<id>` → `contextTokensUsed`) for conversations whose workspace
  folder maps to a task worktree as defined in
  [Workspace layout → Task worktrees](../../workspace-layout.md#task-worktrees).
  `ItemTable.workspaceMetadata.entries` and `composerHeaders` supply workspace
  attribution; Windows and WSL URI forms are normalized.
- Each matching conversation contributes estimated snapshot entries:
  `source=cursor`, `tokens.input=contextTokensUsed`, `tokens.output=0`,
  `tokens.cache_read=0`, `tokens.cache_write=0`, `status="estimated"`, and
  `granularity="snapshot"`.
- Snapshot IDs use the occupancy, context limit, and optional prompt breakdown.
  Timestamps, header recency/checkpoint fields, and generation UUIDs are excluded
  from the semantic ID because they can change without a new occupancy estimate.
  A separate `snapshot_observation` hash identifies the native observation,
  including header version fields, for idempotence across out-of-order and
  multi-store reads. A persistent native ledger records suppressed volatile
  updates as well as emitted snapshots. Recurrence state is tracked separately
  for each store and composer; occupancy returning to an earlier value receives
  a deterministic `:repeat-N` suffix. Native timestamps are not used as global
  chronology because they can be stale or out of order. New rows also carry
  `snapshot_worktree`; backfill and message allocation are scoped to that
  worktree so a shared task directory cannot import another worktree's native
  history. Unscoped legacy rows reserve IDs for collision avoidance but do not
  advance native history. Non-dry Cursor flushes require an explicit or
  workspace-detected persistent state file. If an append succeeds but the final
  state save fails, committed metrics are treated as recovery history so a
  stale in-memory `last` cannot suppress a later recurrence of an older
  occupancy snapshot.
- Legacy JSONL rows without `snapshot_observation` remain opaque semantic
  history. Normalized timestamps have only second precision and are never used
  as native duplicate proof, so subsecond recurrences are retained. Without the
  raw native identity, identical legacy rows cannot be distinguished perfectly;
  this migration limitation is preferred over suppressing a recurrence.
- Reports retain the raw snapshots but summarize each conversation by its latest
  and peak occupancy. Cumulative snapshots are never added together as token
  usage; actual totals remain separate.
- Capture is on demand with `flush --source cursor`; no Cursor Stop hook is
  shipped in this phase. The default reader checks the Linux location, native
  Windows location, and WSL `/mnt/...` Windows installations, reading every
  discovered store; `CURSOR_STATE_DB` or `--cursor-db` explicitly selects one
  store instead.
- Attribution is conservative: `empty-window`, unknown workspaces, conflicting
  workspace IDs, and metadata explicitly marked as non-worktrees do not establish
  a task. Records are aggregated across discovered stores before attribution;
  same-ID disjoint direct/metadata paths are rejected globally rather than
  attributed to separate worktrees. Windows drive and UNC paths are compared
  case-insensitively without collapsing UNC into the POSIX namespace. Damaged
  SQLite/JSON metadata and wrong non-null shapes veto the attribution aggregate;
  malformed `composerData` remains an invalid observation instead of becoming an
  empty dictionary. Explicit null optional metadata containers are treated as
  absent. Live task
  attribution remains unverified because the inspected token-bearing conversation
  was `empty-window` and other records lacked a usable task mapping.

## Limitations

- **Estimated, not actual** — `contextTokensUsed` is cursor's estimate of
  context occupancy, not the API's token usage.
- **Input/prompt side only** — no output tokens, no cache breakdown, no cost.
- **Cumulative** — occupancy grows to the limit, then resets on compaction; it
  is not a per-call delta. Latest/peak summaries describe occupancy, not a
  token total, and raw snapshots must not be summed.
- **Attribution is workspace-dependent** — a conversation is attributed to a
  task only when cursor is opened in that task's worktree. Conversations in
  `empty-window` or other folders have **no task attribution** (verified: the
  test conversation was `empty-window`).
- **Data location** — cursor's `state.vscdb` is Windows-side for this install
  (`/mnt/c/…/Cursor/User/…`). The reader auto-discovers that WSL location, but
  `CURSOR_STATE_DB` or `flush --cursor-db` remains available for nonstandard
  paths.

## Options considered

| Option | Verdict | Why |
| --- | --- | --- |
| Cursor hooks (`stop` / `afterAgentResponse`) | Rejected | Payloads carry no token data. |
| Capture `contextTokensUsed` as an estimate | **Chosen** | The only token-adjacent signal; yields a coarse per-task estimate. |
| Leave cursor a gap | Rejected | The developer needs at least an estimate per task. |

## Consequences

- Cursor contributes a **coarse occupancy estimate**, not true per-call tokens;
  reports must label it as an estimate.
- Task attribution requires cursor to be opened in the task worktree; otherwise
  the conversation is skipped (no task).
- Best-effort signal — useful for rough per-task context pressure, not cost.