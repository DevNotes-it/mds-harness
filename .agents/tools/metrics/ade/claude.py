#!/usr/bin/env python3
"""Claude Code transcript usage reader."""

import hashlib
from pathlib import Path

from metrics_core import _valid_token_values, iso_now, make_entry
from metrics_state import _file_position, _iter_jsonl_bytes

def default_claude_projects():
    return Path.home() / ".claude" / "projects"


def claude_project_dirs(projects_dir, worktree):
    """Candidate claude project directories for `worktree`. Claude Code slugs
    a path by replacing path separators (and dots) with dashes; check both
    variants plus a direct `cwd` field match inside the transcripts."""
    root = Path(projects_dir)
    if not root.is_dir():
        return []
    variants = {
        str(worktree).replace("/", "-"),
        str(worktree).replace("/", "-").replace(".", "-"),
        str(worktree).replace("/", "-").replace(".", ""),
    }
    matches = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and child.name in variants:
            matches.append(child)
    return matches


def read_claude(projects_dir, worktree, file_states):
    """Yield (file_path, entry) for assistant messages with usage in the
    worktree's claude project transcripts. Tail-based like the omp reader."""
    for project_dir in claude_project_dirs(projects_dir, worktree):
        for path in sorted(project_dir.glob("*.jsonl")):
            try:
                stat = path.stat()
            except OSError:
                continue
            key = str(path)
            prev, offset = _file_position(file_states.get(key), stat)
            try:
                with path.open("rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            prefix = data[:offset]
            expected_hash = (prev or {}).get("consumed_hash")
            if prev and expected_hash != \
                    hashlib.sha256(prefix).hexdigest():
                offset = 0
                prefix = b""
            chunk = data[offset:]
            last_nl = chunk.rfind(b"\n")
            if last_nl < 0:
                continue
            complete = chunk[:last_nl + 1]
            consumed = last_nl + 1
            file_states[key] = {
                "inode": stat.st_ino, "size": len(data),
                "offset": offset + consumed,
                "consumed_hash": hashlib.sha256(
                    data[:offset + consumed]).hexdigest(),
            }
            for raw, record in _iter_jsonl_bytes(complete):
                if record.get("type") != "assistant":
                    continue
                message = record.get("message")
                if not isinstance(message, dict):
                    continue
                usage = message.get("usage")
                if not isinstance(usage, dict) or not usage or not \
                        _valid_token_values(usage, (
                            "input_tokens", "output_tokens",
                            "cache_read_input_tokens",
                            "cache_creation_input_tokens")):
                    continue
                details = usage.get("output_tokens_details") or {}
                if not isinstance(details, dict):
                    details = {}
                entry = make_entry(
                    source="claude-code",
                    task=None,
                    session="",  # transcript file name carries the session id
                    message=(message.get("id") or record.get("uuid") or
                             hashlib.sha256(raw).hexdigest()),
                    agent="main",
                    model=message.get("model") or "unknown",
                    provider="anthropic",
                    tokens={
                        "input": usage.get("input_tokens", 0),
                        "output": usage.get("output_tokens", 0),
                        "cache_read": usage.get("cache_read_input_tokens", 0),
                        "cache_write": usage.get("cache_creation_input_tokens", 0),
                    },
                    ts=record.get("timestamp") or iso_now(),
                    reasoning=details.get("thinking_tokens") or None,
                )
                yield path, entry
