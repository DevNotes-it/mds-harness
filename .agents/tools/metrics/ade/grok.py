#!/usr/bin/env python3
"""Grok TUI/headless JSONL usage reader."""

import hashlib
from pathlib import Path
from urllib.parse import unquote

from metrics_core import (
    _valid_token_values,
    epoch_to_iso,
    iso_now,
    make_entry,
    parse_iso,
)
from metrics_paths import under_or_equal
from metrics_state import _file_position, _iter_jsonl_bytes

def default_grok_sessions():
    return Path.home() / ".grok" / "sessions"


def _iter_grok_files(sessions_dir):
    root = Path(sessions_dir)
    if not root.is_dir():
        return
    for path in sorted(root.rglob("updates.jsonl")):
        if path.is_file():
            yield path


def _grok_timestamp(record):
    for key in ("timestamp", "timestamp_us"):
        value = record.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, str):
            parsed = parse_iso(value)
            result = epoch_to_iso(parsed) if parsed is not None \
                else epoch_to_iso(value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            result = epoch_to_iso(value)
        else:
            continue
        if result:
            return result
    return iso_now()


def _grok_usage_entries(record, session_id, raw):
    """Convert one turn_completed update into per-model entries."""
    params = record.get("params") or {}
    if not isinstance(params, dict):
        return []
    update = params.get("update") or {}
    if not isinstance(update, dict) or \
            update.get("sessionUpdate") != "turn_completed":
        return []
    usage = update.get("usage") or {}
    if not isinstance(usage, dict) or not usage:
        return []
    prompt_id = (update.get("prompt_id") or record.get("timestamp_us") or
                 record.get("timestamp"))
    if prompt_id is None:
        prompt_id = hashlib.sha256(raw).hexdigest()
    model_usage = usage.get("modelUsage") or {}
    if not isinstance(model_usage, dict) or not model_usage:
        model_usage = {"unknown": usage}
    entries = []
    for model, values in model_usage.items():
        if not isinstance(values, dict) or not _valid_token_values(values, (
                "inputTokens", "outputTokens", "cachedReadTokens",
                "cacheCreationTokens")):
            continue
        duration = values.get("apiDurationMs")
        if duration is None:
            duration = usage.get("apiDurationMs")
        entry = make_entry(
            source="grok",
            task=None,
            session=session_id,
            message=f"{prompt_id}:{model}",
            agent="main",
            model=model,
            provider="unknown",
            tokens={
                "input": values.get("inputTokens") or 0,
                "output": values.get("outputTokens") or 0,
                "cache_read": values.get("cachedReadTokens") or 0,
                "cache_write": values.get("cacheCreationTokens") or 0,
            },
            ts=_grok_timestamp(record),
            reasoning=values.get("reasoningTokens"),
            duration_ms=duration,
            status=update.get("stop_reason"),
        )
        # Keep the native call count alongside per-turn token totals. When a
        # single model has only the aggregate count, it is safe to reuse it;
        # with multiple models, do not duplicate the aggregate on each row.
        model_calls = values.get("modelCalls")
        if model_calls is None and len(model_usage) == 1:
            model_calls = usage.get("modelCalls")
        if model_calls is not None:
            entry["model_calls"] = model_calls
        entry["granularity"] = "turn"
        entries.append(entry)
    return entries


def read_grok(sessions_dir, worktree, file_states):
    """Yield (file_path, entry) for grok TUI turn_completed updates."""
    for path in _iter_grok_files(sessions_dir):
        try:
            stat = path.stat()
        except OSError:
            continue
        key = str(path)
        prev, offset = _file_position(file_states.get(key), stat)
        cwd = unquote(path.parent.parent.name)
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
        session_id = path.parent.name
        for raw, record in _iter_jsonl_bytes(complete):
            for entry in _grok_usage_entries(record, session_id, raw):
                yield path, entry
