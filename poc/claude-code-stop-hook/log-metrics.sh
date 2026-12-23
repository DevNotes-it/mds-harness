#!/usr/bin/env bash
# Stop hook: appends one JSONL line per assistant model-call (not just the last one
# per turn) to ~/.claude/metrics.jsonl. A single user turn can involve several
# tool-loop round trips, each its own API call with its own usage - we track a
# per-session line offset into the transcript so every call since the previous
# Stop gets logged. Claude Code's transcript can replay identical lines (same
# message id, same usage) across resumes/compaction, so we also keep a
# per-session "seen" set of message ids and skip anything already logged.
set -euo pipefail

input="$(cat)"
transcript="$(jq -r '.transcript_path // empty' <<<"$input")"
session_id="$(jq -r '.session_id // empty' <<<"$input")"

[ -n "$transcript" ] && [ -f "$transcript" ] || exit 0
[ -n "$session_id" ] || exit 0

state_dir="$HOME/.claude/hooks/state"
mkdir -p "$state_dir"
state_file="$state_dir/$session_id.offset"
seen_file="$state_dir/$session_id.seen"
touch "$seen_file"

total=$(wc -l < "$transcript" | tr -d ' ')
offset=0
[ -f "$state_file" ] && offset=$(cat "$state_file" 2>/dev/null || echo 0)
case "$offset" in '' | *[!0-9]*) offset=0 ;; esac
[ "$offset" -gt "$total" ] && offset=0   # transcript was truncated/rewritten (e.g. compaction)

if [ "$offset" -lt "$total" ]; then
  out="$HOME/.claude/metrics.jsonl"
  sed -n "$((offset + 1)),${total}p" "$transcript" \
    | jq -c 'select(.type=="assistant" and .message.usage != null)' \
    | while IFS= read -r m; do
        mid="$(jq -r '.message.id // empty' <<<"$m")"
        # Fall back to a content hash when message.id is absent, so entries
        # without one still dedup correctly instead of all colliding on "".
        key="${mid:-$(printf '%s' "$m" | md5sum | cut -d' ' -f1)}"
        grep -qxF "$key" "$seen_file" && continue
        printf '%s\n' "$key" >> "$seen_file"

        jq -nc \
          --arg ts "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
          --arg session "$session_id" \
          --arg cwd "$PWD" \
          --argjson m "$m" '
          {
            timestamp: $ts,
            session_id: $session,
            cwd: $cwd,
            message_id: ($m.message.id // null),
            model: ($m.message.model // "unknown"),
            input_tokens: ($m.message.usage.input_tokens // 0),
            output_tokens: ($m.message.usage.output_tokens // 0),
            cache_read_tokens: ($m.message.usage.cache_read_input_tokens // 0),
            cache_creation_tokens: ($m.message.usage.cache_creation_input_tokens // 0)
          }' >> "$out"
      done
fi

echo "$total" > "$state_file"
