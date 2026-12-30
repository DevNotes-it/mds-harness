#!/usr/bin/env python3
"""OMP session JSONL usage reader."""

import hashlib
from pathlib import Path

from metrics_core import _valid_token_values, iso_now, make_entry
from metrics_paths import under_or_equal
from metrics_state import _file_position, _iter_jsonl_bytes

def default_omp_sessions():
    return Path.home() / ".omp" / "agent" / "sessions"


def _iter_omp_files(sessions_dir):
    root = Path(sessions_dir)
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*.jsonl")):
        if path.is_file():
            yield path


def _omp_header_cwd(path):
    """Read the session header's `cwd` from the first lines of a session file."""
    try:
        with path.open("rb") as fh:
            for _ in range(4):
                raw = fh.readline()
                if not raw:
                    return None
                for _, record in _iter_jsonl_bytes(raw):
                    if record.get("type") == "session":
                        cwd = record.get("cwd")
                        return cwd if isinstance(cwd, str) else None
    except OSError:
        pass
    return None


def read_omp(sessions_dir, worktree, file_states):
    """Yield (file_path, entry) for assistant messages in sessions whose header
    `cwd` matches `worktree`. Tail-based: only complete new lines per file."""
    for path in _iter_omp_files(sessions_dir):
        try:
            stat = path.stat()
        except OSError:
            continue
        key = str(path)
        prev, offset = _file_position(file_states.get(key), stat)
        cwd = _omp_header_cwd(path)
        if not cwd or not under_or_equal(cwd, worktree):
            file_states[key] = {"inode": stat.st_ino, "size": stat.st_size,
                                "offset": stat.st_size}
            continue
        try:
            with path.open("rb") as fh:
                data = fh.read()
        except OSError:
            continue
        prefix = data[:offset]
        expected_hash = (prev or {}).get("consumed_hash")
        if prev and expected_hash != \
                hashlib.sha256(prefix).hexdigest():
            # The file has the same inode but its consumed prefix changed.
            # Re-read it instead of trusting an offset into different bytes.
            offset = 0
            prefix = b""
        chunk = data[offset:]
        # only complete lines (a trailing partial line is re-read next flush)
        last_nl = chunk.rfind(b"\n")
        if last_nl < 0:
            continue
        complete = chunk[:last_nl + 1]
        consumed = last_nl + 1
        file_states[key] = {
            "inode": stat.st_ino, "size": len(data),
            "offset": offset + consumed,
            "consumed_hash": hashlib.sha256(data[:offset + consumed]).hexdigest(),
        }
        for raw, record in _iter_jsonl_bytes(complete):
            if record.get("type") != "message":
                continue
            message = record.get("message")
            if not isinstance(message, dict) or \
                    message.get("role") != "assistant":
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict) or not usage or not \
                    _valid_token_values(usage, (
                        "input", "output", "cacheRead", "cacheWrite")):
                continue
            entry = make_entry(
                source="omp",
                task=None,
                session="",  # filled by flush from the header id
                message=record.get("id") or hashlib.sha256(raw).hexdigest(),
                agent="main",
                model=message.get("model") or "unknown",
                provider=message.get("provider") or message.get("api") or "unknown",
                tokens={
                    "input": usage.get("input", 0),
                    "output": usage.get("output", 0),
                    "cache_read": usage.get("cacheRead", 0),
                    "cache_write": usage.get("cacheWrite", 0),
                },
                ts=record.get("timestamp") or iso_now(),
                status=message.get("stopReason") or None,
            )
            yield path, entry
