#!/usr/bin/env python3
"""Metrics state, strict JSON/JSONL I/O, and dedup reconciliation."""

import hashlib
import json
import math
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from metrics_core import (
    MetricsValueError,
    StateFileError,
    _identity_key,
    _identity_text,
    _normalize_metrics_entry,
)

def _canonical_state_path(path):
    if path is None:
        return None
    # Resolve symlinks before deriving lock, registry, or temporary paths.
    # Hardlinks cannot be canonicalized by Path.resolve(); they are rejected
    # below rather than risking divergent states after atomic replacement.
    return Path(path).expanduser().resolve()
def _reject_hardlinked_state(path):
    if path is None:
        return
    try:
        if path.stat().st_nlink > 1:
            raise StateFileError(
                f"hardlinked state files are not supported: {path}; "
                "use one canonical state file")
    except FileNotFoundError:
        pass
def _atomic_write_json(path, payload):
    """Write JSON with a unique temporary file in the destination directory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=1, sort_keys=True, default=str,
                      allow_nan=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
def load_state(path):
    path = _canonical_state_path(path)
    if path and path.is_file():
        try:
            payload = _load_json_strict(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError, OSError):
            return {}
        # Callers expect a mapping. Invalid top-level shapes are treated as
        # missing state so exceptional discovery can recover existing rows.
        return payload if isinstance(payload, dict) else {}
    return {}
def save_state(path, state):
    if not path:
        return
    path = _canonical_state_path(path)
    _reject_hardlinked_state(path)
    _atomic_write_json(path, state)
@contextmanager
def _flush_state_lock(state_path):
    """Serialize stateful flushes that share a canonical state file.

    The lock covers the state read through the final save. The lock file is a
    runtime artifact and is deliberately left in place; unlinking it would
    allow another process to lock a different inode.
    """
    state_path = _canonical_state_path(state_path)
    if state_path is None:
        yield
        return
    _reject_hardlinked_state(state_path)
    lock_path = Path(str(state_path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock_file:
        try:
            import fcntl
        except ImportError:  # pragma: no cover - Windows-native fallback
            import msvcrt
            lock_file.seek(0)
            if not lock_file.read(1):
                lock_file.write("\0")
                lock_file.flush()
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
def _reject_json_constant(value):
    raise ValueError(f"non-finite JSON constant is not allowed: {value}")
def _parse_json_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"non-finite JSON number is not allowed: {value}")
    return result
def _load_json_strict(text):
    return json.loads(
        text,
        parse_constant=_reject_json_constant,
        parse_float=_parse_json_float,
    )
def _iter_jsonl_bytes(data):
    """Yield ``(raw_line, object)`` for valid UTF-8 JSON object lines.

    Native logs can contain a crash-truncated UTF-8 sequence or valid JSON
    with the wrong top-level shape. Both are ignored without replacement
    decoding, which could otherwise turn a damaged payload into a real row.
    ``NaN`` and infinities are not valid JSON and are rejected as well.
    """
    for raw in data.split(b"\n"):
        raw = raw.strip()
        if not raw:
            continue
        try:
            record = _load_json_strict(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(record, dict):
            yield raw, record
def _iter_jsonl_file(path, strict=False):
    """Read JSONL, optionally failing closed when the file cannot be read.

    Malformed JSON fragments are always skipped.  Callers that use the result
    for deduplication or reporting use ``strict=True`` so an I/O error is not
    mistaken for an empty metrics file.
    """
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        if strict:
            raise StateFileError(
                f"cannot read JSONL file: {path}: {exc}"
            ) from exc
        return
    yield from _iter_jsonl_bytes(data)
def _state_section(parent, key):
    """Return a dictionary state section, replacing malformed JSON shapes."""
    section = parent.get(key)
    if not isinstance(section, dict):
        section = {}
        parent[key] = section
    return section
def _file_position(previous, stat):
    """Return a validated previous file state and byte offset.

    Watermark JSON is user-modifiable runtime state. Wrong shapes, negative
    offsets, and non-integer offsets restart discovery instead of reaching
    ``seek`` or comparison operators with invalid types.
    """
    if not isinstance(previous, dict):
        return None, 0
    if previous.get("inode") != stat.st_ino:
        return None, 0
    size = previous.get("size", 0)
    offset = previous.get("offset", 0)
    if isinstance(size, bool) or not isinstance(size, (int, float)) or size < 0:
        return None, 0
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return None, 0
    if size > stat.st_size or offset > stat.st_size or offset > sys.maxsize:
        return None, 0
    return previous, offset
def file_states_for_worktree(state, source, worktree):
    """Return JSONL offsets scoped to one task worktree.

    Legacy offsets were global by file path. A flush for one task could therefore
    consume another task's files before that task was ever flushed. Ignore those
    legacy offsets; existing message IDs provide deduplication during migration.
    """
    source_state = _state_section(state, source)
    worktrees = _state_section(source_state, "worktrees")
    task_state = _state_section(worktrees, str(worktree))
    return _state_section(task_state, "files")
def _entry_has_id(entry):
    """Whether an entry has a real (including malformed-typed) ID value.

    Only JSON null and the empty string are legacy empty-ID markers. In
    particular, zero, false, an empty list, and an empty object are distinct
    JSON values and must not be collapsed into the legacy fingerprint path.
    """
    if not isinstance(entry, dict):
        return False
    message = entry.get("message")
    return message is not None and message != ""
def _entry_fingerprint(entry):
    """Return a stable, type-preserving fingerprint for legacy empty IDs.

    The old readers wrote ``message: ""`` when a native ID was unavailable.
    Compare all usage fields except the ID, task, and capture time; counts are
    consumed one-for-one so identical records are not collapsed. The typed
    representation prevents numeric/string and container/JSON-string collisions.
    """
    payload = {key: value for key, value in entry.items()
               if key not in {"message", "task", "ts"}}
    encoded = json.dumps(_identity_key(payload), sort_keys=True,
                         default=str, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()
def _entry_identity(entry):
    if not isinstance(entry, dict):
        return None
    return tuple(_identity_key(entry.get(field))
                 for field in ("source", "session", "message"))
def load_existing_message_ids(task_dir):
    """Load message IDs, legacy fingerprints, and prior normalized entries."""
    ids = set()
    legacy = {}
    entries = []
    metrics = task_dir / "metrics.jsonl"
    if metrics.is_file():
        for _, entry in _iter_jsonl_file(metrics, strict=True):
            entries.append(entry)
            if _entry_has_id(entry):
                ids.add(_entry_identity(entry))
            else:
                fingerprint = _entry_fingerprint(entry)
                legacy[fingerprint] = legacy.get(fingerprint, 0) + 1
    return {"ids": ids, "legacy": legacy, "entries": entries,
            "metrics_path": metrics}
def entry_is_duplicate(entry, seen):
    """Check and consume one existing ID or legacy empty-ID entry."""
    if not isinstance(entry, dict):
        return True
    key = _entry_identity(entry)
    if key in seen["ids"]:
        return True
    # Readers may replace a missing native ID with a deterministic fallback
    # string. That string must still match an old empty-ID row by fingerprint;
    # malformed non-string IDs must never enter this compatibility path.
    message = entry.get("message")
    if message is None or isinstance(message, str):
        fingerprint = _entry_fingerprint(entry)
        count = seen["legacy"].get(fingerprint, 0)
        if count:
            seen["legacy"][fingerprint] = count - 1
            seen["ids"].add(key)
            return True
    seen["ids"].add(key)
    return False
def _replace_existing_metric_entry(entry, seen):
    """Last-wins reconciliation for a changed existing normalized row.

    Native Claude transcripts can replay a message ID with corrected usage.
    The task metrics file is the committed history, so the matching row is
    replaced atomically rather than appending a second count or retaining the
    first, stale value. Malformed and partial lines are preserved unchanged.
    """
    if not isinstance(entry, dict):
        return False
    path = Path(seen.get("metrics_path") or "")
    if not path.is_file():
        return False
    identity = _entry_identity(entry)
    if identity is None:
        return False
    existing = [item for item in seen.get("entries", [])
                if isinstance(item, dict) and _entry_identity(item) == identity]
    if not existing:
        return False
    if all(_entry_fingerprint(item) == _entry_fingerprint(entry)
           for item in existing):
        return False
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise StateFileError(
            f"cannot read metrics for reconciliation: {path}: {exc}") from exc
    lines = raw.splitlines(keepends=True)
    matches = []
    for index, line in enumerate(lines):
        try:
            parsed = _load_json_strict(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(parsed, dict) and _entry_identity(parsed) == identity:
            matches.append(index)
    if not matches:
        return False
    replacement = json.dumps(_normalize_metrics_entry(entry),
                             separators=(",", ":"), default=str,
                             allow_nan=False).encode("utf-8") + b"\n"
    last_match = matches[-1]
    output = []
    for index, line in enumerate(lines):
        if index in matches:
            if index == last_match:
                output.append(replacement)
            continue
        output.append(line)
    fd, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(b"".join(output))
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, path.stat().st_mode & 0o777)
        except OSError:
            pass
        os.replace(temporary, path)
    except OSError as exc:
        raise StateFileError(
            f"cannot reconcile metrics file {path}: {exc}") from exc
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
    retained = [item for item in seen.get("entries", [])
                if not (isinstance(item, dict) and
                        _entry_identity(item) == identity)]
    position = len(retained)
    for index, item in enumerate(seen.get("entries", [])):
        if isinstance(item, dict) and _entry_identity(item) == identity:
            position = index
            break
    retained.insert(position, _normalize_metrics_entry(entry))
    seen["entries"] = retained
    return True
def _append_jsonl(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as fh:
        # A crashed writer may leave a partial final line. Preserve those bytes,
        # but terminate that line before appending so the recovered row remains
        # independently parseable instead of being concatenated onto it.
        fh.seek(0, os.SEEK_END)
        if fh.tell() > 0:
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                fh.write(b"\n")
        for entry in entries:
            payload = json.dumps(entry, separators=(",", ":"),
                                 default=str, allow_nan=False).encode("utf-8")
            fh.write(payload + b"\n")
