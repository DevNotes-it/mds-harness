# PoC: Claude Code Stop-hook token metrics

A standalone **Claude Code** `Stop` hook that appends per-model-call token
usage to `~/.claude/metrics.jsonl`. This is a **reference / PoC snapshot** of
the Stop-hook approach — it is *not* the production path (see *Relationship to
PR #5*).

> Verbatim copy of the live hook (`~/.claude/hooks/log-metrics.sh`, sha256
> `4357266c…`, captured 2026-12-23). This version is **verified correct** —
> see *Verification* below.

## Files

- `log-metrics.sh` — the hook script.
- `settings.sample.json` — the `hooks.Stop` registration to merge into
  `~/.claude/settings.json`.

## Approach

On every Claude Code `Stop` event (fires once per user *turn*, after the whole
tool-loop finishes):

1. Read `transcript_path` + `session_id` from the hook payload (stdin).
2. Per-session **line offset** in `~/.claude/hooks/state/<session_id>.offset`:
   `sed -n "$((offset+1)),${total}p"` reads only the transcript lines added
   since the last Stop. Offset resets to 0 if `offset > total` (transcript
   truncated/rewritten, e.g. compaction).
3. **Dedup** via a per-session seen-set `~/.claude/hooks/state/<session_id>.seen`:
   each assistant message is keyed on `message.id` (content-hash fallback when
   the id is absent); anything already logged is skipped (`grep -qxF`).
4. Append one JSONL line per new call to `~/.claude/metrics.jsonl`.

The seen-set is **persistent across offset chunks**, so duplicates that span a
chunk boundary are still caught.

## Why dedup is required (the pitfall this avoids)

Claude Code's transcript **replays duplicate assistant lines**: the same
`message.id` appears 2–3× consecutively (adjacent, gap=1) with **identical
`usage`** but different `uuid`/`timestamp`/`length` — so the lines are *not*
byte-identical and `uniq` will not catch them.

An earlier revision of this hook had **no dedup** and over-counted ~2.3×
(verified: 14,889 / 18,083 vs. the correct 6,377 / 9,431 on a real 16-call
transcript). The current version fixes this with the persistent seen-set.

## Verification (2026-12-23)

Synthetic transcript `msg_A×2, msg_B×3, msg_C×1, null-id×1`:

| | entries | input | output |
|---|---|---|---|
| Expected (deduped, null-id kept) | 4 | 670 | 280 |
| Hook output | **4** ✓ | **670** ✓ | **280** ✓ |

- Duplicates collapsed to one entry each (msg_A, msg_B).
- Null-`message.id` entry kept (deduped by content hash `de3d869e…`).
- Re-running the hook on the same transcript adds **0** entries (offset +
  seen-set persist) — idempotent.

## Relationship to PR #5

This PoC is **redundant** with the production claude-code capture in PR #5:

- `mds_metrics.py read_claude` already reads `~/.claude/projects/<slug>/*.jsonl`
  **tail-incrementally**, **dedups by `message_id`** (a `seen` set keyed on
  `(source, session, message_id)`), and attributes to tasks via the worktree
  convention — verified exact.
- The production `Stop` trigger (`_ensure_claude_stop_hook` in
  `mds_customize.py`) invokes `mds_metrics.py flush --source claude-code
  --auto`, which uses that reader and writes `<task-dir>/metrics.jsonl`.

This PoC writes to an **orphaned** `~/.claude/metrics.jsonl` (not the per-task
file) and is global (not task-scoped). It is kept here to document the
Stop-hook pattern and its dedup requirement. See
[ADR 0003](../../docs/design/adr/0003-cli-agent-token-capture.md).