# PoC: Claude Code Stop-hook token metrics

A standalone **Claude Code** `Stop` hook that appends per-model-call token
usage to `~/.claude/metrics.jsonl`. This is a **proof-of-concept / reference
snapshot** of the Stop-hook approach — it is *not* the production path.

> ⚠️ This directory is a **verbatim copy** of the live hook
> (`~/.claude/hooks/log-metrics.sh`, sha256 `4357266c…`, captured
> 2026-12-23), kept as-is to document the approach **and its known bug**.
> Do not deploy it as-is — see *Known bug* below.

## Files

- `log-metrics.sh` — the hook script (verbatim snapshot).
- `settings.sample.json` — the `hooks.Stop` registration to merge into
  `~/.claude/settings.json`.

## Approach

On every Claude Code `Stop` event (fires once per user *turn*, after the
whole tool-loop finishes):

1. Read `transcript_path` + `session_id` from the hook payload (stdin).
2. Keep a per-session **line offset** in
   `~/.claude/hooks/state/<session_id>.offset`.
3. `sed -n "$((offset+1)),${total}p"` the transcript lines added since the
   last Stop, select assistant messages with `usage`, and append one JSONL
   line per call to `~/.claude/metrics.jsonl`.
4. Reset the offset to 0 if `offset > total` (transcript truncated/rewritten,
   e.g. compaction).

This correctly captures **every** model call in a turn (not just the last —
an earlier `tail -n1` version captured only ~0.7% of tokens).

## Known bug: over-counts ~2.3× (no `message_id` dedup)

Claude Code's transcript **replays duplicate assistant lines**: the same
`message.id` appears 2–3× consecutively (adjacent, gap=1) with **identical
`usage`** but different `uuid`/`timestamp`/`length` (so the lines are *not*
byte-identical — `uniq` will not catch them).

The hook logs **every** replayed line, so each call is counted 2–3×.

Verified against a real transcript (16 unique `message.id`s, 29 usage lines):

| | input | output |
|---|---|---|
| Correct (deduped by `message.id`) | 6,377 | 9,431 |
| Hook as-is (all 29 lines) | 14,889 | 18,083 |
| **Over-count** | **2.3×** | **1.9×** |

## Required fix

Dedup the processed chunk by `message.id` (keep first occurrence; duplicates
carry identical usage, so first vs last is equivalent). Order-preserving jq:

```sh
| jq -cs 'reduce .[] as $x ({s:{},o:[]};
            ($x.message.id) as $id
            | if $id == null then .o += [$x]
              elif .s[$id] then .
              else .s[$id] = true | .o += [$x] end)
          | .o[]'
```

inserted between the `select(...)` filter and the `while read` loop.

## Relationship to PR #5

This PoC is **redundant** with the production claude-code capture in PR #5:

- `mds_metrics.py read_claude` already reads `~/.claude/projects/<slug>/*.jsonl`
  **tail-incrementally**, **dedups by `message_id`** (via a `seen` set keyed on
  `(source, session, message_id)`), and attributes to tasks via the worktree
  convention — verified exact (matches deduped ground truth).
- The production `Stop` trigger (`_ensure_claude_stop_hook` in
  `mds_customize.py`) invokes `mds_metrics.py flush --source claude-code
  --auto`, which uses that reader and writes `<task-dir>/metrics.jsonl`.

This PoC writes to an **orphaned** `~/.claude/metrics.jsonl` (not the per-task
file) and over-counts. It is kept here only to document the Stop-hook pattern
and its pitfalls. See [ADR 0003](../../docs/design/adr/0003-cli-agent-token-capture.md).