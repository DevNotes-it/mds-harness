# 0005: VS Code Insiders Copilot Chat token capture

| Field      | Value                                      |
| ---------- | ------------------------------------------ |
| Status     | Accepted                                   |
| Date       | 2026-12-30                                 |
| Decided by | Dariusz Luber                              |
| Scope      | Metrics feature (P8-METRICS) — VS Code     |

## Context

The stable VS Code extension API does not expose Copilot Chat token usage.
VS Code Insiders persists native usage in
`~/.vscode-server-insiders/data/agentSessionData/*/session.db`, with companion
records in `~/.copilot/session-state/**/events.jsonl`.

A read-only inspection found 1,781 raw `turn_usage` rows, reducing to 1,667
unique `(sdkSessionId, serviceRequestId)` native groups. Of these, 1,612 have
exact companion usage matches: 1,588 same-source and 24 cross-source/subagent
groups. The remaining groups comprise 47 checkpoint-only and eight with
neither exact usage nor checkpoint evidence. Companion logs contain 16,724
usage records but only 14,563 unique accounting triples; replicated copies
commonly differ only in `data.usage.cost`.

## Decision

Add an on-demand, read-only `vscode` reader. Version 1 emits **exact,
same-source `session.usage_record` matches only**. Cross-source/subagent and
checkpoint-only groups remain pending; no checkpoint row is emitted.

### Native identity and joins

- Group native rows by
  `(_meta["vscode.modelCall"].sdkSessionId,
  _meta["vscode.modelCall"].serviceRequestId)`. Replicated rows must agree on
  stable per-call token/model/provider-call fields and native turn identity;
  conflicting groups are skipped.
- Do not use native `eventId` as the companion join key. Use every companion
  `events.jsonl` log, joining on service request ID and then requiring the
  accounting `sourceSessionId` to equal the native SDK session for v1.
- Companion identity is the full triple
  `(data.usage.accounting.sourceSessionId, sequence, usageId)`. Sequence alone
  is not unique. Replicated copies are compared after removing only
  `data.usage.cost`; any other payload conflict invalidates the match.
- Validate exact matches on input, output, cache-read, and model. Missing
  native turn anchors do not invalidate an otherwise unique same-source pair.
  Cross-source anchor validation is deferred rather than guessed.

### Normalized fields

For an exact record, `session` is `accounting.sourceSessionId`; `message` is
`accounting:` plus the full SHA-256 of canonical JSON for the accounting
triple. Accounting IDs are compared and emitted in lowercase. Tokens, model,
provider, cache-write, reasoning, duration, TTFT, and status come from the event
usage, with native `modelCall` used only for optional duration/TTFT/agent
fallbacks. Missing optional fields stay absent; missing required token fields
or an invalid/missing event timestamp skips the row. Top-level aggregate,
direct-turn, cumulative, and raw `model.model_call_success` records are never
summed or emitted.

Native and metadata identities retain their JSON/SQLite types during joins and
deduplication; string display normalization is not used to authorize exact
matches. Pending recovery validates raw entry field types before normalization,
so malformed pending rows are skipped rather than repaired into valid rows.
Mixed identity types and damaged workspace evidence remain ambiguous and do
not authorize attribution or fallback.

### Attribution and persistence

- Inspect `session_metadata` schema before selecting columns; many databases
  lack `turn_id`. Support turn-specific metadata when present.
- Use `copilot.worktree.path`, `copilot.workingDirectory`,
  `copilot.workingDirectories`, and the agent-host working-directory keys as
  workspace signals. Provider metadata supplies SDK association only and is
  turn-scoped. `copilot.project.uri` and `copilot.worktree.repositoryRoot` are
  not task worktrees. Attribution is evaluated per native database/group, never
  by globally unioning paths for an SDK. Disjoint signals are skipped; an
  explicit worktree signal takes precedence over a compatible parent directory.
  Unscoped metadata that cannot be associated with a native SDK/turn is marked
  ambiguous rather than discarded, and cannot fall through to companion
  workspace attribution.
- If native attribution is absent, companion fallback uses the actual log
  directory's `workspace.yaml`, only for a unique single-source log context.
  Replicated logs must agree. Multi-source logs and logs with
  `session.resume`/`session.context_changed` do not use this fallback, preventing
  retroactive reattribution. A parent workspace is not guessed into a nested
  task.
- Non-dry VS Code flushes require a persistent state file. Its ledger records
  native-group and accounting identities with task, task directory, and
  worktree. It prevents repeated or replicated logs from emitting one call into
  multiple task ledgers and prevents moving an emitted call to another worktree.
  Dry runs remain read-only and may run without state.
- Stateful flushes share `<state-file>.lock`, covering the state read through
  the final save. Cross-task deduplication therefore requires tasks to use the
  same state file; a second process cannot claim an entry from a stale snapshot.
- `<state-file>.tasks.json` is a separate persistent registry of task
  directories. Every non-dry VS Code flush registers its task, so missing or
  empty state can still locate prior metrics even when task directories are not
  siblings. An exceptional common-ancestor scan covers pre-registry layouts;
  neither runtime file is a native ADE store.
- The ledger is write-ahead. A new row is first stored as a pending ledger
  record containing its normalized entry; state is saved before the JSONL
  append, then the record is marked committed and state is saved again. After a
  crash, an existing accounting row commits its pending record. If the row is
  absent, only the recorded owning task may append the stored entry; other tasks
  keep the identity reserved without emitting a duplicate. Existing accounting
  rows are also recovered into the ledger when state is missing or empty.
- JSONL appends are newline-safe. If a crash leaves a partial final line, the
  next append terminates that line before writing recovered rows. Malformed
  fragments are preserved and ignored by readers rather than concatenated with
  new JSON. An unreadable metrics file is a fatal flush/render error rather
  than an empty result. Corrupt SQLite stores raise a controlled source error;
  every SQLite path is opened through an escaped read-only URI.

## Verification

The complete metrics fixture suite contains 151 tests. The synthetic VS Code
fixtures cover mirrored native databases and replicated companion records,
cost-only differences, non-cost conflicts, sequence collisions with distinct
usage IDs, exact field enrichment and optional-field fallbacks, checkpoint-only
followed by a late exact event, missing and mixed turn anchors, turn-specific
and multi-SDK metadata, actual-log-directory fallback, context changes,
conflicting explicit/working/agent workspaces, cross-source pending rows,
cross-task ledger idempotency, concurrent processes, crashes before and after
the JSONL append, partial appends, and missing or empty state recovery across
task layouts and with a missing registry. Additional regressions cover
canonical lowercase accounting IDs, type-preserving native/metadata identities,
raw pending-entry schema validation, and damaged or null Cursor metadata in the
related reader suites. The 2026-12-30 review-fix revision passed fresh focused
reviews with no remaining findings.

The native scans establish schema and identity behavior only. They do not
establish live attribution to an MDS task worktree. Stable VS Code and
Windows-native stores remain unverified.

## Consequences

The reader is available through `flush --source vscode`, with
`--vscode-sessions` and `--copilot-session-state` overrides, and appears in
`doctor`. Checkpoint-only rows become eligible only when an exact accounting
record appears later. Cross-source/subagent calls and context-ambiguous
companion fallback remain documented v1 limitations. Native `turn_usage` keeps
one row per turn per database, so multiple same-source model calls in that turn
can collapse into one native group; v1 emits at most one exact match per group,
not a complete per-call history. The feature remains tokens-only.
