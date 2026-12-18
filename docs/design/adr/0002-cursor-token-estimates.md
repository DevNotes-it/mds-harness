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

## Decided handling (implementation pending)

- A cursor reader reads cursor's `state.vscdb` (`cursorDiskKV` →
  `composerData:<id>` → `contextTokensUsed`) for conversations whose workspace
  folder maps to a task worktree (`.worktrees/<project>/<task>/<repo>`).
- Each matching conversation contributes one estimated entry:
  `source=cursor`, `tokens.input=contextTokensUsed`, `tokens.output=0`,
  `tokens.cache_read=0`, `tokens.cache_write=0`, `status="estimated"`.
- Trigger: a cursor `stop` hook (fires after each agent response) invokes
  `flush --source cursor`; also runnable on demand.
- **Not yet implemented** — this ADR records the decision; the reader lands in
  the metrics tool as a follow-up.

## Limitations

- **Estimated, not actual** — `contextTokensUsed` is cursor's estimate of
  context occupancy, not the API's token usage.
- **Input/prompt side only** — no output tokens, no cache breakdown, no cost.
- **Cumulative** — occupancy grows to the limit, then resets on compaction; it
  is not a per-call delta.
- **Attribution is workspace-dependent** — a conversation is attributed to a
  task only when cursor is opened in that task's worktree. Conversations in
  `empty-window` or other folders have **no task attribution** (verified: the
  test conversation was `empty-window`).
- **Data location** — cursor's `state.vscdb` is Windows-side for this install
  (`/mnt/c/…/Cursor/User/…`); the tool reads it via that path.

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