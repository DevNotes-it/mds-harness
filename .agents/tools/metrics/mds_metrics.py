#!/usr/bin/env python3
"""mds_metrics — capture and render LLM usage metrics per task (P8-METRICS).

Reads the ADEs' native usage stores (read-only), normalizes to the v1 schema,
and appends to each task's committed `metrics.jsonl`. No network, no cost
computation. Stdlib only (ADR 0001).

Sources:
  opencode     ~/.local/share/opencode/opencode.db  (SQLite, read-only)
  omp          ~/.omp/agent/sessions/**/*.jsonl     (session files)
  claude-code  ~/.claude/projects/<slug>/*.jsonl    (transcripts)
  copilot-cli  ~/.copilot/session-store.db          (SQLite usage events)
  grok         ~/.grok/sessions/**/updates.jsonl   (TUI/headless turns)
  vscode       ~/.vscode-server-insiders/.../agentSessionData (Copilot Chat)
  cursor       state.vscdb                         (estimated snapshots)

Commands: flush · render · summary · doctor · rollup.  See sdlc spec:
sdlc/mds-harness/tasks/p8-metrics-cost-tracking/spec.md
"""

import argparse
import hashlib
import json
import math
import os
import posixpath
import sqlite3
import sys
import tempfile
import time
from contextlib import contextmanager
from urllib.parse import unquote, urlparse
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1


class MetricsSourceError(Exception):
    """Raised when a native store cannot be read safely."""


class MetricsValueError(ValueError):
    """Raised when a native value cannot be represented in schema v1."""


# --- schema -----------------------------------------------------------------

REQUIRED_FIELDS = (
    "v", "ts", "source", "task", "session", "message", "agent", "model",
    "provider", "tokens",
)
TOKEN_FIELDS = ("input", "output", "cache_read", "cache_write")


def _identity_text(value):
    """Return a hashable, deterministic representation of a JSON value.

    Native stores and damaged metrics files can contain valid JSON with the
    wrong shape. Identity fields are strings in schema v1; canonicalizing other
    JSON values keeps deduplication total without pretending that a list or
    object is a valid native identifier.
    """
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, (bool, int, float)):
        return str(value)
    try:
        return json.dumps(value, sort_keys=True, default=str,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return str(value)


def _identity_key(value):
    """Return a hashable key that preserves JSON value types.

    Unlike display normalization, this is used for deduplication. Strings,
    numbers, booleans, nulls, arrays, and objects therefore cannot collapse
    into one another merely because their display representations match.
    """
    if value is None:
        return ("null",)
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, int):
        return ("int", value)
    if isinstance(value, float):
        return ("float", repr(value))
    if isinstance(value, str):
        return ("string", value)
    if isinstance(value, (list, tuple)):
        return ("array", tuple(_identity_key(item) for item in value))
    if isinstance(value, dict):
        return ("object", tuple(sorted(
            (str(key), _identity_key(item)) for key, item in value.items())))
    return ("other", str(value))


def _normalize_metrics_entry(entry):
    """Normalize identity/display fields without discarding malformed rows.

    The row remains available for deduplication and diagnostics, while fields
    used as dictionary keys or set members are always hashable. Token and
    optional numeric fields are deliberately left intact; readers validate
    those separately before doing arithmetic.
    """
    if not isinstance(entry, dict):
        return None
    normalized = dict(entry)
    for key in (
            "source", "task", "session", "message", "agent", "model",
            "provider", "snapshot_observation", "snapshot_store",
            "snapshot_worktree", "native_turn_id"):
        if key in normalized and normalized[key] is not None:
            normalized[key] = _identity_text(normalized[key])
    return normalized


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        try:
            return math.isfinite(float(value))
        except OverflowError:
            return False
    return math.isfinite(value)


def _token_number(value, default=0):
    return value if _finite_number(value) else default


def _time_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if _finite_number(value) else None
    if isinstance(value, str):
        try:
            result = float(value)
        except (ValueError, OverflowError):
            return None
        return result if math.isfinite(result) else None
    return None


def _watermark(value):
    """Return a safe SQLite rowid watermark, or zero for malformed state."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    # SQLite rowids are signed 64-bit integers. Larger JSON integers cannot be
    # bound to a query and must not be allowed to crash or suppress a flush.
    if value > 9223372036854775807:
        return 0
    return value


def _readonly_sqlite_uri(path):
    """Return a properly escaped read-only SQLite URI for ``path``."""
    return Path(path).expanduser().resolve().as_uri() + "?mode=ro"


def _valid_token_values(mapping, fields):
    if not isinstance(mapping, dict):
        return False
    return all(
        field not in mapping or mapping[field] is None or
        _finite_number(mapping[field])
        for field in fields
    )


def make_entry(source, task, session, message, agent, model, provider,
               tokens, ts, reasoning=None, duration_ms=None, ttft_ms=None,
               status=None):
    normalized_tokens = {k: tokens.get(k, 0) for k in TOKEN_FIELDS}
    if any(not _finite_number(normalized_tokens[field])
           for field in TOKEN_FIELDS):
        raise MetricsValueError(
            f"{source} token values must be finite numbers")
    for name, value in (("reasoning_tokens", reasoning),
                        ("duration_ms", duration_ms),
                        ("ttft_ms", ttft_ms)):
        if value is not None and not _finite_number(value):
            raise MetricsValueError(
                f"{source} {name} must be a finite number")
    entry = {
        "v": SCHEMA_VERSION,
        "ts": ts,
        "source": source,
        "task": task,
        "session": session,
        "message": message,
        "agent": agent,
        "model": model,
        "provider": provider,
        "tokens": normalized_tokens,
    }
    if reasoning is not None:
        entry["reasoning_tokens"] = reasoning
    if duration_ms is not None:
        entry["duration_ms"] = duration_ms
    if ttft_ms is not None:
        entry["ttft_ms"] = ttft_ms
    if status is not None:
        entry["status"] = status
    return entry


def iso_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value):
    """ISO 8601 -> epoch seconds; None when unparseable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (ValueError, AttributeError):
        return None


def normalize_timestamp(value):
    """Normalize native ISO strings and epoch values to UTC ISO 8601."""
    if value is None or value == "":
        return iso_now()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return epoch_to_iso(value) or iso_now()
    if isinstance(value, str):
        parsed = parse_iso(value)
        if parsed is not None:
            return epoch_to_iso(parsed) or iso_now()
        result = epoch_to_iso(value)
        if result:
            return result
    return iso_now()


def epoch_to_iso(value):
    if value is None or value == "":
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    # Accept seconds, milliseconds, microseconds, or nanoseconds. Native stores
    # use different units; opencode currently uses milliseconds.
    if value > 1e17:
        value /= 1e9
    elif value > 1e14:
        value /= 1e6
    elif value > 1e12:
        value /= 1e3
    try:
        return datetime.fromtimestamp(value, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return None


# --- workspace + state ------------------------------------------------------

def find_workspace(start):
    """Walk up from `start` looking for a directory holding `.mds-harness`."""
    current = Path(start).resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".mds-harness").is_dir():
            return candidate
    return None


def default_state_file(workspace):
    return workspace / ".mds-harness" / ".metrics" / "state.json"


class StateFileError(Exception):
    """Raised when a state file cannot provide safe shared identity."""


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


def under_or_equal(path, root):
    """True when `path` equals `root` or lives under it.

    Compare path ancestry rather than string prefixes. In particular, ``/``
    is a parent of every absolute path; ``root + os.sep`` would incorrectly
    produce ``//`` and make root containment fail.
    """
    if not path or not root:
        return False
    try:
        path = Path(path).resolve()
        root = Path(root).resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        return False
    return path == root or root in path.parents


def resolve_task_from_cwd():
    """Resolve (task_dir, worktree) from the current directory via the
    worktree convention `<workspace>/.worktrees/<project>/<task>/<repo>`.
    Returns None when the cwd is not inside a task worktree."""
    parts = Path.cwd().resolve().parts
    if ".worktrees" not in parts:
        return None
    wi = parts.index(".worktrees")
    if len(parts) - wi < 4:
        return None
    project, task = parts[wi + 1], parts[wi + 2]
    worktree = Path(*parts[:wi + 4])
    workspace = Path(*parts[:wi])
    candidates = [
        worktree / "sdlc" / project / "tasks" / task,
        workspace / ".mds-harness" / "sdlc" / project / "tasks" / task,
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate, worktree
    return None


# --- opencode reader ---------------------------------------------------------

def default_opencode_db():
    return Path.home() / ".local" / "share" / "opencode" / "opencode.db"


def read_opencode(db_path, worktree, wm_v1=0, wm_v2=0):
    """Yield every assistant message whose session directory matches
    ``worktree``.

    The historical watermark arguments are accepted for call compatibility but
    deliberately do not filter rows. OpenCode can update a message in place,
    and SQLite can replace a database and reuse rowids; a monotonic rowid-only
    scan would miss both. Full reconciliation is idempotent through the
    persisted message identities. A missing table is skipped; a corrupt or
    unreadable SQLite store raises ``MetricsSourceError``.
    """
    _watermark(wm_v1)
    _watermark(wm_v2)
    db_path = Path(db_path)
    if not db_path.is_file():
        return
    uri = _readonly_sqlite_uri(db_path)
    con = None

    def parse(data):
        if not isinstance(data, dict):
            return None
        tokens = data.get("tokens") or {}
        if not isinstance(tokens, dict) or not tokens:
            return None
        cache = tokens.get("cache") or {}
        if not isinstance(cache, dict):
            cache = {}
        if not _valid_token_values(tokens, ("input", "output", "reasoning")) or \
                not _valid_token_values(cache, ("read", "write")):
            return None
        model = data.get("model")
        if isinstance(model, dict):  # V2: model object
            model_id = model.get("id") or "unknown"
            provider = model.get("providerID") or "unknown"
        else:  # V1: flat fields
            model_id = data.get("modelID") or "unknown"
            provider = data.get("providerID") or "unknown"
        return tokens, cache, model_id, provider

    def base_entry(gen, row, data, parsed, ts, ttft=None, duration=None):
        tokens, cache, model_id, provider = parsed
        return make_entry(
            source="opencode",
            task=None,  # filled by flush
            session=row["sid"] or "",
            message=row["mid"] or f"{gen}:{row['rid']}",
            agent=data.get("agent") or "unknown",
            model=model_id,
            provider=provider,
            tokens={
                "input": tokens.get("input")
                if _finite_number(tokens.get("input")) else 0,
                "output": tokens.get("output")
                if _finite_number(tokens.get("output")) else 0,
                "cache_read": cache.get("read")
                if _finite_number(cache.get("read")) else 0,
                "cache_write": cache.get("write")
                if _finite_number(cache.get("write")) else 0,
            },
            ts=ts,
            reasoning=tokens.get("reasoning")
            if _finite_number(tokens.get("reasoning")) else None,
            ttft_ms=ttft,
            duration_ms=duration,
            status=data.get("finish") or None,
        )

    def query_rows(query):
        try:
            return list(con.execute(query))
        except sqlite3.OperationalError as exc:
            if str(exc).startswith("no such table:"):
                return []
            raise MetricsSourceError(str(exc)) from exc
        except sqlite3.DatabaseError as exc:
            raise MetricsSourceError(str(exc)) from exc

    try:
        con = sqlite3.connect(uri, uri=True)
        con.row_factory = sqlite3.Row

        # V1 generation: message + session.
        rows = query_rows("""
            SELECT m.rowid AS rid, m.id AS mid, m.session_id AS sid,
                   m.data AS data, s.directory AS dir
            FROM message m
            LEFT JOIN session s ON s.id = m.session_id
            ORDER BY m.rowid
        """)
        for row in rows:
            if not row["dir"] or not under_or_equal(row["dir"], worktree):
                continue
            try:
                data = _load_json_strict(row["data"])
            except (ValueError, UnicodeDecodeError, TypeError):
                continue
            if not isinstance(data, dict) or data.get("role") != "assistant":
                continue
            parsed = parse(data)
            if not parsed:
                continue
            t = data.get("time")
            if isinstance(t, dict):
                completed = t.get("completed")
                created = t.get("created")
            else:
                completed = created = t
            timestamp = completed if completed is not None else created
            ts = normalize_timestamp(timestamp)
            yield "v1", row["rid"], base_entry("v1", row, data, parsed, ts)

        # V2 generation: session_message + session_v2.
        rows = query_rows("""
            SELECT sm.rowid AS rid, sm.id AS mid, sm.session_id AS sid,
                   sm.type AS type, sm.data AS data, sv.directory AS dir
            FROM session_message sm
            LEFT JOIN session_v2 sv ON sv.id = sm.session_id
            ORDER BY sm.rowid
        """)
        for row in rows:
            if not row["dir"] or not under_or_equal(row["dir"], worktree):
                continue
            try:
                data = _load_json_strict(row["data"])
            except (ValueError, UnicodeDecodeError, TypeError):
                continue
            if not isinstance(data, dict):
                continue
            # V2 stores the message kind in session_message.type. The JSON
            # payload often has no role (or a stale role), so it cannot be used
            # as the authority for filtering user/system/compaction records.
            if row["type"] != "assistant":
                continue
            parsed = parse(data)
            if not parsed:
                continue
            t = data.get("time") or {}
            if not isinstance(t, dict):
                t = {}
            created = _time_number(t.get("created"))
            completed = _time_number(t.get("completed"))
            first_token = _time_number(t.get("firstToken"))
            ts = epoch_to_iso(completed) if completed is not None else iso_now()
            ttft = duration = None
            if created is not None and first_token is not None:
                ttft = first_token - created
            if created is not None and completed is not None:
                duration = completed - created
            yield "v2", row["rid"], \
                base_entry("v2", row, data, parsed, ts, ttft, duration)
    except MetricsSourceError:
        raise
    except sqlite3.DatabaseError as exc:
        raise MetricsSourceError(f"cannot read OpenCode store {db_path}: {exc}") from exc
    finally:
        if con is not None:
            con.close()


# --- omp reader ---------------------------------------------------------------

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


# --- claude-code reader --------------------------------------------------------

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


# --- copilot-cli reader -------------------------------------------------------

def default_copilot_db():
    return Path.home() / ".copilot" / "session-store.db"


# A resolved row belonging to another worktree is different from a row whose
# session has no cwd yet. The flush watermark may advance past the former, but
# must remain before the latter until late attribution becomes available.
_COPILOT_OTHER_WORKTREE = object()


def read_copilot(db_path, worktree, wm=0):
    """Yield every copilot-cli usage event for the caller to reconcile.

    ``None`` marks a row whose session has no usable ``cwd``. The private
    ``_COPILOT_OTHER_WORKTREE`` sentinel marks a row resolved to another
    worktree. The historical watermark argument is accepted for compatibility
    but does not filter rows: a replaced database can reuse rowids, and full
    reconciliation is idempotent through persisted event identities.
    """
    _watermark(wm)
    db_path = Path(db_path)
    if not db_path.is_file():
        return
    uri = _readonly_sqlite_uri(db_path)
    con = None
    try:
        con = sqlite3.connect(uri, uri=True)
        con.row_factory = sqlite3.Row
        query = """
            SELECT e.rowid AS rid, e.*, s.cwd AS session_cwd
            FROM assistant_usage_events e
            LEFT JOIN sessions s ON s.id = e.session_id
            ORDER BY e.rowid
        """
        for row in con.execute(query):
            data = dict(row)
            cwd = data.get("session_cwd")
            if not cwd:
                yield data["rid"], None
                continue
            if not under_or_equal(cwd, worktree):
                yield data["rid"], _COPILOT_OTHER_WORKTREE
                continue
            session = data.get("session_id") or ""
            message = data.get("event_id") or data.get("id")
            if message is None:
                message = f"{session}:{data.get('turn_index')}:{data['rid']}"
            ttft = data.get("time_to_first_token_ms")
            if ttft is None:
                ttft = data.get("output_ttft_ms")
            entry = make_entry(
                source="copilot-cli",
                task=None,
                session=session,
                message=str(message),
                agent=data.get("agent_id") or "unknown",
                model=(data.get("model") or
                       data.get("copilot_usage_model") or "unknown"),
                provider="unknown",
                tokens={
                    "input": data.get("input_tokens") or 0,
                    "output": data.get("output_tokens") or 0,
                    "cache_read": data.get("cache_read_tokens") or 0,
                    "cache_write": data.get("cache_write_tokens") or 0,
                },
                ts=normalize_timestamp(data.get("created_at")),
                reasoning=data.get("reasoning_tokens"),
                duration_ms=data.get("duration_ms"),
                ttft_ms=ttft,
                status=data.get("finish_reason"),
            )
            yield data["rid"], entry
    except sqlite3.OperationalError as exc:
        if str(exc).startswith("no such table:"):
            return
        raise MetricsSourceError(str(exc)) from exc
    except sqlite3.DatabaseError as exc:
        raise MetricsSourceError(
            f"cannot read copilot-cli store {db_path}: {exc}") from exc
    finally:
        if con is not None:
            con.close()


# --- grok CLI reader ----------------------------------------------------------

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


# --- cursor reader ------------------------------------------------------------

def _cursor_db_candidates(home=None, wsl_root=None):
    """Return Linux, native Windows, and WSL Cursor database candidates."""
    home = Path.home() if home is None else Path(home)
    linux = (home / ".config" / "Cursor" / "User" / "globalStorage" /
             "state.vscdb")
    windows = (home / "AppData" / "Roaming" / "Cursor" / "User" /
               "globalStorage" / "state.vscdb")
    candidates = [linux]
    if os.name == "nt":
        candidates.insert(0, windows)
    else:
        candidates.append(windows)
        root = Path("/mnt") if wsl_root is None else Path(wsl_root)
        try:
            candidates.extend(sorted(root.glob(
                "*/Users/*/AppData/Roaming/Cursor/User/globalStorage/"
                "state.vscdb")))
        except OSError:
            pass
    # Keep the order stable while avoiding duplicate paths on unusual setups.
    return list(dict.fromkeys(candidates))


def cursor_databases(home=None, wsl_root=None):
    """Return every existing Cursor store, or the default path if none exist."""
    configured = os.environ.get("CURSOR_STATE_DB")
    if configured:
        return [Path(configured).expanduser()]
    candidates = _cursor_db_candidates(home=home, wsl_root=wsl_root)
    existing = [candidate for candidate in candidates if candidate.is_file()]
    # Return the native Linux path when nothing exists so doctor can show a
    # useful location; an explicit override remains the best option for WSL.
    return existing or candidates[:1]


def default_cursor_db(home=None, wsl_root=None):
    return cursor_databases(home=home, wsl_root=wsl_root)[0]


_CURSOR_INVALID_JSON = object()
_CURSOR_INVALID_STORE = object()


def _cursor_sqlite_missing_table(error):
    """Whether a SQLite error only reports an absent table."""
    return isinstance(error, sqlite3.OperationalError) and \
        str(error).startswith("no such table:")


def _cursor_json(value):
    if isinstance(value, (bytes, memoryview)):
        try:
            value = bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            return _CURSOR_INVALID_JSON
    if isinstance(value, str):
        try:
            value = _load_json_strict(value)
        except (ValueError, TypeError):
            # Includes syntax errors, oversized integers, and non-finite
            # exponent literals such as ``1e999``.
            return _CURSOR_INVALID_JSON
    return value if isinstance(value, dict) else _CURSOR_INVALID_JSON


def _cursor_valid_uri_shape(uri):
    """Return whether known Cursor URI fields have native shapes.

    Cursor can persist optional URI containers and fields as JSON null.  Null
    means absent for attribution; other non-string/non-dictionary shapes are
    damaged metadata and must not silently authorize a match.
    """
    if uri is None or isinstance(uri, str):
        return True
    if not isinstance(uri, dict):
        return False
    return all(
        key not in uri or _cursor_valid_uri_shape(uri[key])
        for key in ("fsPath", "path", "external")
    )


def _cursor_uri_path(uri):
    """Convert Cursor's file URI shapes to a local absolute path.

    Cursor stores Windows paths as ``c:\\...``, ``/c:/...``, and encoded
    ``file:///c%3A/...`` URIs. WSL exposes the same drive under ``/mnt/c``.
    """
    if isinstance(uri, dict):
        for key in ("fsPath", "path", "external"):
            path = _cursor_uri_path(uri.get(key))
            if path:
                return path
        return None
    if not isinstance(uri, str):
        return None
    value = uri.strip()
    if value.startswith("file://"):
        try:
            parsed = urlparse(value)
            value = unquote(parsed.path)
        except (ValueError, UnicodeError):
            return None
        if parsed.netloc and parsed.netloc != "localhost":
            value = f"//{parsed.netloc}{value}"
    value = value.replace("\\", "/")
    # /c:/Users/... -> /mnt/c/Users/...
    if len(value) >= 3 and value[0] == "/" and value[2] == ":" \
            and value[1].isalpha():
        value = f"/mnt/{value[1].lower()}/{value[3:].lstrip('/')}"
    # c:/Users/... -> /mnt/c/Users/...
    elif len(value) >= 2 and value[1] == ":" and value[0].isalpha():
        value = f"/mnt/{value[0].lower()}/{value[2:].lstrip('/')}"
    return value if value.startswith("/") else None


def _cursor_comparison_path(value):
    """Normalize a Cursor path without collapsing UNC path namespaces."""
    normalized = _cursor_uri_path(str(value)) or str(value)
    normalized = posixpath.normpath(normalized.replace("\\", "/"))
    parts = normalized.split("/")
    is_drive_path = (len(parts) > 2 and parts[0] == "" and
                     parts[1] == "mnt" and len(parts[2]) == 1 and
                     parts[2].isalpha())
    if is_drive_path or normalized.startswith("//"):
        return normalized.casefold()
    return normalized


def _cursor_path_matches(path, worktree):
    """Compare Cursor paths using Windows-aware, case-insensitive semantics."""
    path = _cursor_comparison_path(path)
    worktree = _cursor_comparison_path(worktree)
    if not path.startswith("/") or not worktree.startswith("/"):
        return False
    if path == worktree:
        return True
    prefix = worktree if worktree.endswith("/") else worktree + "/"
    return path.startswith(prefix)


def _cursor_paths_conflict(paths):
    """Return whether paths identify disjoint workspace locations."""
    normalized = []
    for path in paths:
        comparison = _cursor_comparison_path(path)
        if comparison not in normalized:
            normalized.append(comparison)
    for index, path in enumerate(normalized):
        for other in normalized[index + 1:]:
            if not _cursor_path_matches(path, other) and not _cursor_path_matches(
                    other, path):
                return True
    return False


def _cursor_merge_workspace_metadata(metadata, records):
    """Merge workspace metadata, returning false for a damaged row.

    A workspace ID can occur in more than one auto-discovered store. Keeping
    all paths is what lets the caller reject disjoint attributions globally;
    overwriting one store's entry would hide that conflict. Metadata is also
    an attribution authority: if its JSON or shape is damaged, the caller must
    veto attribution rather than letting another store's valid row fill the
    gap. The boolean result makes that policy explicit to the store reader.
    """
    for key, value in records.items():
        if key != "workspaceMetadata.entries":
            continue
        parsed = _cursor_json(value)
        if parsed is _CURSOR_INVALID_JSON or not isinstance(parsed, dict):
            return False
        # Absent and null entries members are the valid empty-metadata
        # representation; other present values must have the native list shape.
        entries = parsed.get("entries")
        if entries is None:
            entries = []
        if not isinstance(entries, list):
            return False
        for item in entries:
            if not isinstance(item, dict):
                return False
            workspace_id = item.get("workspaceId")
            if not isinstance(workspace_id, (str, int, float)) or \
                    isinstance(workspace_id, bool):
                return False
            folder_uri = item.get("folderUri")
            if "folderUri" in item and not _cursor_valid_uri_shape(folder_uri):
                return False
            path_items = item.get("paths")
            if path_items is None:
                path_items = []
            if not isinstance(path_items, list):
                return False
            for path_item in path_items:
                if not isinstance(path_item, dict):
                    return False
                if "uri" in path_item and not _cursor_valid_uri_shape(
                        path_item["uri"]):
                    return False
            info = item.get("worktreeInfo")
            if info is None:
                info = {}
            if not isinstance(info, dict):
                return False
            is_worktree = info.get("isWorktree")
            if is_worktree is not None and not isinstance(is_worktree, bool):
                return False

            paths = []
            folder = _cursor_uri_path(folder_uri)
            if folder:
                paths.append(folder)
            for path_item in path_items:
                path = _cursor_uri_path(path_item.get("uri"))
                if path:
                    paths.append(path)
            workspace_id = str(workspace_id)
            existing = metadata.get(workspace_id)
            if existing is None:
                metadata[workspace_id] = {
                    "paths": paths, "is_worktree": is_worktree,
                }
                continue
            existing["paths"].extend(paths)
            # A non-worktree marker in any store is a conservative veto. If
            # neither store has a marker, retain the unknown state.
            if is_worktree is False or existing["is_worktree"] is False:
                existing["is_worktree"] = False
            elif existing["is_worktree"] is None:
                existing["is_worktree"] = is_worktree
    return True


def _cursor_workspace_metadata(records):
    metadata = {}
    if not _cursor_merge_workspace_metadata(metadata, records):
        return _CURSOR_INVALID_JSON
    return metadata


def _cursor_workspace_details(data, header, metadata):
    """Return paths, workspace IDs, and whether attribution is unambiguous."""
    invalid_data = data is _CURSOR_INVALID_JSON
    invalid_metadata = metadata is _CURSOR_INVALID_JSON
    if not isinstance(data, dict):
        data = {}
    if not isinstance(header, dict):
        header = {}
    if not isinstance(metadata, dict):
        metadata = {}
    header_json = _cursor_json(header.get("value"))
    invalid_header = header_json is _CURSOR_INVALID_JSON
    if invalid_header:
        header_json = {}
    header_json = header_json or {}
    identifiers = [
        data.get("workspaceIdentifier"),
        header_json.get("workspaceIdentifier"),
    ]
    workspace_ids = [header.get("workspaceId")]
    workspace_ids.extend(
        identifier.get("id") for identifier in identifiers
        if isinstance(identifier, dict) and identifier.get("id") is not None)
    paths = []
    valid = not invalid_header and not invalid_data and not invalid_metadata

    # An explicit empty-window marker is not evidence for any task, even if a
    # stale header happens to carry another workspace id.
    if any(isinstance(identifier, dict) and
           str(identifier.get("id")) == "empty-window"
           for identifier in identifiers) or \
            str(header.get("workspaceId")) == "empty-window":
        valid = False
    # A stale header must not make one conversation attributable to multiple
    # workspaces. Conflicting IDs are ambiguous, so skip the conversation.
    if len({str(workspace_id) for workspace_id in workspace_ids
            if workspace_id is not None}) > 1:
        valid = False
    # Known non-worktree metadata vetoes both metadata and direct-URI
    # attribution for the same conversation. This avoids turning a stale or
    # unrelated workspace record into a task match.
    def is_non_worktree(workspace_id):
        workspace = metadata.get(str(workspace_id))
        return isinstance(workspace, dict) and \
            workspace.get("is_worktree") is False

    if any(is_non_worktree(workspace_id)
           for workspace_id in workspace_ids if workspace_id is not None):
        valid = False

    for identifier in identifiers:
        if not isinstance(identifier, dict):
            continue
        if str(identifier.get("id")) == "empty-window":
            continue
        path = _cursor_uri_path(identifier.get("uri"))
        if path:
            paths.append(path)
    for workspace_id in workspace_ids:
        if workspace_id is None or str(workspace_id) == "empty-window":
            continue
        workspace = metadata.get(str(workspace_id), {})
        if not isinstance(workspace, dict):
            workspace = {}
        # The veto above handles known non-worktrees; unknown metadata is
        # allowed to supply paths, while explicit false values are skipped.
        if workspace.get("is_worktree") is False:
            continue
        workspace_paths = workspace.get("paths") or []
        if isinstance(workspace_paths, list):
            paths.extend(workspace_paths)
    if _cursor_paths_conflict(paths):
        valid = False
    return {"paths": paths, "workspace_ids": workspace_ids, "valid": valid}


def _cursor_workspace_paths(data, header, metadata):
    details = _cursor_workspace_details(data, header, metadata)
    return details["paths"] if details["valid"] else []


def _cursor_timestamp(data, header):
    if not isinstance(data, dict):
        data = {}
    if not isinstance(header, dict):
        header = {}
    for value in (
            data.get("lastUpdatedAt"),
            data.get("conversationCheckpointLastUpdatedAt"),
            header.get("lastUpdatedAt"), header.get("checkpointAt")):
        if isinstance(value, (int, float)):
            result = epoch_to_iso(value)
            if result:
                return result
        elif isinstance(value, str):
            parsed = parse_iso(value)
            if parsed is not None:
                return epoch_to_iso(parsed)
            # Some Cursor fields are numeric strings rather than ISO dates.
            result = epoch_to_iso(value)
            if result:
                return result
    return iso_now()


def _cursor_snapshot_digest(data):
    """Identify a semantic occupancy snapshot, not its volatile timestamps.

    Cursor may update header recency/checkpoint fields without changing the
    occupancy. Those fields must not create duplicate metrics entries. The
    prompt breakdown distinguishes different occupancy compositions when the
    native record provides it; generation UUIDs and timestamps are deliberately
    excluded because they change independently of the estimate.
    """
    identity = {
        key: data.get(key)
        for key in ("contextTokensUsed", "contextTokenLimit",
                    "promptTokenBreakdown")
    }
    encoded = json.dumps(identity, default=str, sort_keys=True,
                         allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def _cursor_entry_fingerprint(entry):
    """Extract the semantic digest from a Cursor snapshot message ID."""
    message = str(entry.get("message") or "")
    session = str(entry.get("session") or "")
    prefix = f"{session}:" if session else ""
    if prefix and message.startswith(prefix):
        message = message[len(prefix):]
    elif ":" in message:
        message = message.split(":", 1)[1]
    else:
        return None
    return message.split(":", 1)[0] or None


def _cursor_observation_digest(data, fingerprint, header=None):
    """Identify a native observation without making it the semantic ID.

    Cursor versions can live in either ``composerData`` or ``composerHeaders``.
    Include both so a header-only timestamp change remains a distinct native
    observation. The semantic snapshot digest remains independent of these
    volatile fields.
    """
    if not isinstance(data, dict):
        data = {}
    if header is None:
        # Keep direct callers of the compatibility helper useful as well as
        # the database reader, which supplies the header separately.
        header = data.get("_header") or {}
    if not isinstance(header, dict):
        header = {}
    version_keys = (
        "conversationCheckpointLastUpdatedAt", "lastUpdatedAt",
        "latestChatGenerationUUID",
    )
    version = {key: data.get(key) for key in version_keys}
    header_version_keys = (
        "createdAt", "lastUpdatedAt", "checkpointAt", "recency",
    )
    for key in header_version_keys:
        if header.get(key) is not None:
            version[f"header.{key}"] = header.get(key)
    # Some Cursor versions keep these native fields in the header's JSON
    # value rather than in its columns. Include both representations so a
    # header-only update cannot collapse to the same observation digest.
    header_value = _cursor_json(header.get("value"))
    if header_value is _CURSOR_INVALID_JSON:
        header_value = {}
    header_value = header_value or {}
    for key in header_version_keys:
        if header_value.get(key) is not None:
            version[f"header_value.{key}"] = header_value.get(key)
    identity = {
        "data": {key: value for key, value in data.items()
                 if key != "_header"},
        "header_version": version,
        "snapshot": fingerprint,
    }
    encoded = json.dumps(identity, default=str, sort_keys=True,
                         allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def _cursor_seen_for_worktree(seen, worktree):
    """Return Cursor dedup/allocation state scoped to one worktree.

    ``snapshot_worktree`` is present on newly written Cursor rows. Rows from
    other worktrees and legacy rows without that discriminator contribute their
    message IDs to ``reserved_ids`` to avoid collisions in a shared task file,
    but are excluded from native observation and ``last_S`` history. This keeps
    another worktree's row from suppressing a real observation or being imported
    as native history.
    """
    scoped = {
        "ids": set(), "legacy": {}, "entries": [],
        "reserved_ids": set(seen.get("reserved_ids", set())),
    }
    entries = [item for item in (seen.get("entries") or [])
               if isinstance(item, dict)]
    if not entries and seen.get("ids"):
        # Compatibility for callers that constructed a seen mapping manually
        # without normalized entries. IDs alone cannot establish worktree
        # ownership, so reserve them without importing them as history.
        scoped["reserved_ids"].update(seen["ids"])
        return scoped

    for item in entries:
        if item.get("source") != "cursor":
            continue
        entry_worktree = item.get("snapshot_worktree")
        if not entry_worktree:
            if _entry_has_id(item):
                scoped["reserved_ids"].add(_entry_identity(item))
            continue
        if str(entry_worktree) != str(worktree):
            if _entry_has_id(item):
                scoped["reserved_ids"].add(_entry_identity(item))
            continue
        scoped["entries"].append(item)
        if _entry_has_id(item):
            scoped["ids"].add(_entry_identity(item))
        else:
            fingerprint = _entry_fingerprint(item)
            scoped["legacy"][fingerprint] = \
                scoped["legacy"].get(fingerprint, 0) + 1
    return scoped


def _cursor_empty_policy_state():
    return {"ledger": {}, "last": {}, "observations": {}}


def _cursor_normalize_policy_state(cursor_state):
    """Make every Cursor policy level a mapping before it is accessed.

    JSON objects can contain valid but wrong-shaped children. Replacing only
    the malformed child keeps the surrounding valid state intact; existing
    metrics are subsequently used for Cursor backfill/deduplication.
    """
    if not isinstance(cursor_state, dict):
        return _cursor_empty_policy_state()
    ledger = _state_section(cursor_state, "ledger")
    last = _state_section(cursor_state, "last")
    observations = _state_section(cursor_state, "observations")
    for composer, composer_ledger in list(ledger.items()):
        if not isinstance(composer_ledger, dict):
            ledger[composer] = {}
            continue
        for observation, record in list(composer_ledger.items()):
            if not isinstance(record, dict):
                composer_ledger[observation] = {}
    for store, composers in list(last.items()):
        if not isinstance(composers, dict):
            last[store] = {}
    for store, store_observations in list(observations.items()):
        if not isinstance(store_observations, dict):
            observations[store] = {}
            continue
        for composer, composer_observations in list(store_observations.items()):
            if not isinstance(composer_observations, dict):
                store_observations[composer] = {}
                continue
            for observation, record in list(composer_observations.items()):
                if not isinstance(record, dict):
                    composer_observations[observation] = {}
    return cursor_state


def _cursor_task_policy_state(state, task_dir, worktree):
    """Return persistent Cursor state scoped to both task and worktree."""
    cursor = _state_section(state, "cursor")
    tasks = _state_section(cursor, "tasks")
    task_state = _state_section(tasks, str(task_dir))
    worktrees = _state_section(task_state, "worktrees")
    cursor_state = _state_section(worktrees, str(worktree))
    _state_section(cursor_state, "ledger")
    _state_section(cursor_state, "last")
    # The global ledger prevents duplicate emission of an exact (composer,O).
    # The observations ledger is per store and remembers every store that saw
    # that observation, including stores whose row was not the representative.
    _state_section(cursor_state, "observations")
    return _cursor_normalize_policy_state(cursor_state)


def _cursor_backfill_policy_state(cursor_state, entries, observations=(),
                                  worktree=None):
    """Backfill native identities and per-store semantic history.

    When ``worktree`` is supplied, only rows explicitly scoped to that
    worktree are imported. Legacy/unscoped rows are not native history: their
    IDs may be reserved for collision avoidance, but they cannot prove an
    observation or advance ``last_S`` for another worktree.

    Legacy rows without ``snapshot_observation`` are opaque semantic history.
    In particular, normalized timestamps have only second precision and cannot
    prove that two native observations are identical. They are deliberately
    not used to populate the native ledger or ``last`` history; repeat IDs still
    retain them so an ambiguous recurrence is emitted rather than hidden.
    """
    cursor_state = _cursor_normalize_policy_state(cursor_state)
    normalized_entries = []
    for entry in entries:
        normalized = _normalize_metrics_entry(entry)
        if normalized is not None:
            normalized_entries.append(normalized)
    entries = normalized_entries
    normalized_observations = []
    for entry in observations:
        normalized = _normalize_metrics_entry(entry)
        if normalized is not None:
            normalized_observations.append(normalized)
    observations = normalized_observations
    if worktree is not None:
        entries = [
            item for item in entries
            if item.get("source") == "cursor" and
            item.get("snapshot_worktree") and
            str(item.get("snapshot_worktree")) == str(worktree)
        ]
    ledger = cursor_state.setdefault("ledger", {})
    last = cursor_state.setdefault("last", {})
    existing_last = {
        (str(store or ""), composer)
        for store, composers in last.items()
        for composer in composers
    }
    observation_stores = {}
    composer_stores = {}
    recovered_last = {}
    for item in observations:
        observation = item.get("snapshot_observation")
        store = item.get("snapshot_store")
        if store:
            composer_stores.setdefault(item.get("session"), set()).add(store)
            if observation is not None:
                key = (item.get("session"), observation)
                observation_stores.setdefault(key, set()).add(store)

    for item in entries:
        if item.get("source") != "cursor":
            continue
        observation = item.get("snapshot_observation")
        if observation is None:
            continue
        composer = str(item.get("session") or "")
        snapshot = _cursor_entry_fingerprint(item)
        store = item.get("snapshot_store")
        if not store:
            # A pre-snapshot_store row can be associated with a current raw
            # observation only when that observation has one unambiguous store.
            stores = observation_stores.get(
                (item.get("session"), observation), set())
            if len(stores) == 1:
                store = next(iter(stores))
            elif len(composer_stores.get(item.get("session"), set())) == 1:
                # With one current store for this composer, store identity is
                # unambiguous even when the old O is no longer in the DB.
                store = next(iter(composer_stores[item.get("session")]))
        composer_ledger = ledger.setdefault(composer, {})
        record = composer_ledger.get(observation)
        recovered_from_metrics = record is None
        if record is None:
            composer_ledger[observation] = {
                "message": item.get("message"),
                "snapshot": snapshot,
                "store": store,
            }
        else:
            if not record.get("message") and item.get("message"):
                record["message"] = item["message"]
            if not record.get("snapshot") and snapshot:
                record["snapshot"] = snapshot
            if not record.get("store") and store:
                record["store"] = store
        record_entry = dict(item)
        if store:
            record_entry["snapshot_store"] = store
        _cursor_record_store_observation(
            cursor_state, record_entry, message=item.get("message"),
            update_last=bool(store), existing_last=existing_last)
        if recovered_from_metrics and store and snapshot is not None:
            # A failed final state save can leave ``last`` older than the
            # committed metrics. Reconcile that one-sided history instead of
            # suppressing a later recurrence of an older snapshot.
            recovered_last[(store, composer)] = snapshot

    for (store, composer), snapshot in recovered_last.items():
        _cursor_update_last_snapshot(
            cursor_state, store, composer, snapshot)


def _cursor_last_snapshot(cursor_state, store, composer):
    # Never borrow another store's history. The empty key is only for direct
    # compatibility callers that have no store identity at all.
    cursor_state = _cursor_normalize_policy_state(cursor_state)
    last = cursor_state.setdefault("last", {})
    store_key = "" if store is None else _identity_text(store)
    composer_key = _identity_text(composer)
    return last.get(store_key, {}).get(composer_key)


def _cursor_update_last_snapshot(cursor_state, store, composer, snapshot):
    cursor_state = _cursor_normalize_policy_state(cursor_state)
    store_key = "" if store is None else _identity_text(store)
    composer_key = _identity_text(composer)
    if snapshot is not None:
        cursor_state.setdefault("last", {}).setdefault(
            store_key, {})[composer_key] = snapshot


def _cursor_record_store_observation(cursor_state, entry, message=None,
                                     update_last=True, existing_last=None):
    """Remember one native observation in its own store's history.

    The global ``ledger`` controls emission, while this per-store ledger also
    records observations that lost the representative choice. When requested,
    a store's last_S is advanced only for its first sight of an O, so repeated
    flushes cannot move it backwards or borrow another store's history.
    """
    if not isinstance(entry, dict):
        return False
    cursor_state = _cursor_normalize_policy_state(cursor_state)
    observation = entry.get("snapshot_observation")
    if observation is None:
        return False
    store = entry.get("snapshot_store")
    store_key = str(store or "")
    composer = str(entry.get("session") or "")
    observation = str(observation)
    snapshot = _cursor_entry_fingerprint(entry)
    observations = cursor_state.setdefault("observations", {})
    store_observations = observations.setdefault(store_key, {})
    composer_observations = store_observations.setdefault(composer, {})
    is_new = observation not in composer_observations
    record = composer_observations.get(observation)
    if record is None:
        composer_observations[observation] = {
            "message": message, "snapshot": snapshot, "store": store,
        }
    else:
        if not record.get("message") and message:
            record["message"] = message
        if not record.get("snapshot") and snapshot:
            record["snapshot"] = snapshot
        if not record.get("store") and store:
            record["store"] = store
    if is_new and update_last and snapshot is not None:
        # JSONL append order is capture order for migration. Once a persistent
        # last_S exists, old metrics must not overwrite it.
        if existing_last is None or (store_key, composer) not in existing_last:
            _cursor_update_last_snapshot(
                cursor_state, store, composer, snapshot)
    return is_new


def _cursor_allocate_cursor_message(entry, seen):
    """Allocate a semantic ID, retaining recurrences with repeat suffixes.

    The caller scopes ``entries`` and ``ids`` to one worktree. ``reserved_ids``
    contains only ambiguous legacy/unscoped IDs; they prevent collisions but
    do not contribute recurrence counts or native history.
    """
    if not isinstance(entry, dict):
        return ""
    seen.setdefault("ids", set())
    seen.setdefault("entries", [])
    seen.setdefault("reserved_ids", set())
    session = str(entry.get("session") or "")
    fingerprint = _cursor_entry_fingerprint(entry)
    if fingerprint and session:
        base = f"{session}:{fingerprint}"
    else:
        base = str(entry.get("message") or "")
    entry["message"] = base
    key = _entry_identity(entry)
    same = [item for item in seen["entries"]
            if isinstance(item, dict) and item.get("source") == "cursor" and
            str(item.get("session") or "") == session and
            _cursor_entry_fingerprint(item) == fingerprint]
    if key not in seen["ids"] and key not in seen["reserved_ids"] and not same:
        seen["ids"].add(key)
        seen["entries"].append(entry)
        return base

    occurrence = len(same) + 1
    while True:
        candidate = f"{base}:repeat-{occurrence}"
        candidate_entry = dict(entry)
        candidate_entry["message"] = candidate
        candidate_key = _entry_identity(candidate_entry)
        if candidate_key not in seen["ids"] and \
                candidate_key not in seen["reserved_ids"]:
            entry["message"] = candidate
            seen["ids"].add(candidate_key)
            seen["entries"].append(entry)
            return candidate
        occurrence += 1


def _cursor_legacy_entry_is_duplicate(entry, seen):
    """Compatibility for rows that predate native observation hashes.

    There is no native duplicate proof for these rows. Prefer retaining a
    recurrence (including when normalized timestamps are equal) over silently
    losing an occupancy reset; the metrics row remains the semantic history.
    """
    if not entry.get("message") and \
            _cursor_entry_fingerprint(entry) is None:
        seen.setdefault("legacy", {})
        return entry_is_duplicate(entry, seen)
    _cursor_allocate_cursor_message(entry, seen)
    return False


def _cursor_capture_cursor_entries(candidates, seen, cursor_state,
                                   worktree=None):
    """Apply the native ledger policy to a batch of Cursor entries.

    Exact ``(composer, O)`` observations are idempotent globally, while every
    store records its own observation and last_S history. For a new O, suppress
    the single global row only when every store's previous semantic fingerprint
    already equals S; otherwise emit one row (a volatile update is ledgered but
    not appended). Emission and repeat-ID allocation are separate phases:
    allocation is sorted by (S, O), while last_S follows first-seen capture
    order rather than native time. When ``worktree`` is supplied, existing
    metrics are scoped before both backfill and message allocation.
    """
    cursor_state = _cursor_normalize_policy_state(cursor_state)
    normalized_candidates = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        normalized = dict(candidate)
        for key in ("snapshot_observation", "snapshot_store",
                    "snapshot_worktree"):
            if key in normalized and normalized[key] is not None:
                normalized[key] = _identity_text(normalized[key])
        normalized_candidates.append(normalized)
    candidates = normalized_candidates
    if worktree is not None:
        seen = _cursor_seen_for_worktree(seen, worktree)
    seen.setdefault("ids", set())
    seen.setdefault("entries", [])
    seen.setdefault("legacy", {})
    _cursor_backfill_policy_state(
        cursor_state, seen["entries"], observations=candidates,
        worktree=worktree)

    groups = {}
    emitted = []
    for index, entry in enumerate(candidates):
        observation = entry.get("snapshot_observation")
        if observation is None:
            if not _cursor_legacy_entry_is_duplicate(entry, seen):
                emitted.append((index, entry))
            continue
        composer = str(entry.get("session") or "")
        key = (composer, str(observation))
        groups.setdefault(key, []).append((index, entry))

    # If the same native observation occurs in multiple stores, choose a
    # store-independent representative. Exact O matches never depend on the
    # order in which the databases happened to be selected.
    representatives = []
    for items in groups.values():
        representative = min(items, key=lambda pair: (
            pair[1].get("snapshot_store") is None,
            str(pair[1].get("snapshot_store") or ""),
            str(pair[1].get("message") or ""), pair[0]))
        representatives.append(representative)

    pending = []
    for index, entry in representatives:
        composer = str(entry.get("session") or "")
        observation = str(entry["snapshot_observation"])
        snapshot = _cursor_entry_fingerprint(entry)
        store = entry.get("snapshot_store")
        composer_ledger = cursor_state["ledger"].setdefault(composer, {})
        is_new_global = observation not in composer_ledger
        group_items = groups[(composer, observation)]
        # Capture every store's prior semantic history before updating any of
        # them. One store with last_S == S must not veto another store whose
        # last_S differs: the exact (composer,O) group gets one global emission
        # unless every store already had this semantic snapshot.
        prior_last = [
            _cursor_last_snapshot(
                cursor_state, item.get("snapshot_store"),
                str(item.get("session") or ""))
            for _, item in group_items
        ] if is_new_global else []

        if is_new_global:
            composer_ledger[observation] = {
                "message": None, "snapshot": snapshot, "store": store,
            }
        else:
            record = composer_ledger[observation]
            if not record.get("snapshot") and snapshot:
                record["snapshot"] = snapshot
            if not record.get("store") and store:
                record["store"] = store

        # Record every store in an exact (composer,O) group, not just the
        # representative. In particular, a later timestamp change in a store
        # that was only a duplicate representative candidate must see the same
        # last_S and be suppressed as volatile. This also makes repeated
        # flushes idempotent without relying on database iteration order.
        for _, item in group_items:
            item_store = item.get("snapshot_store")
            item_composer = str(item.get("session") or "")
            # An already-global O may be an old volatile update. Initialize a
            # newly discovered store's history, but never move an existing
            # last_S backwards just because that old O is being re-read.
            update_last = is_new_global or _cursor_last_snapshot(
                cursor_state, item_store, item_composer) is None
            _cursor_record_store_observation(
                cursor_state, item, update_last=update_last)

        if not is_new_global:
            continue
        if snapshot is not None and prior_last and all(
                previous == snapshot for previous in prior_last):
            # A native observation can be suppressed as volatile while still
            # remaining in the global and per-store ledgers. Missing history
            # (None) is different from S and therefore causes one emission.
            continue
        pending.append((index, entry))

    # Repeat suffixes are assigned by semantic fingerprint and observation
    # hash, never by SQLite/DB iteration order. Keep the returned entries in
    # capture order for compatibility with existing metrics consumers.
    pending.sort(key=lambda pair: (
        _cursor_entry_fingerprint(pair[1]) or "",
        str(pair[1].get("snapshot_observation") or ""),
        str(pair[1].get("snapshot_store") or ""), pair[0]))
    for index, entry in pending:
        composer = str(entry.get("session") or "")
        observation = str(entry["snapshot_observation"])
        message = _cursor_allocate_cursor_message(entry, seen)
        record = cursor_state["ledger"][composer][observation]
        record["message"] = message
        record["snapshot"] = _cursor_entry_fingerprint(entry)
        record["store"] = entry.get("snapshot_store")
        emitted.append((index, entry))

    emitted.sort(key=lambda pair: pair[0])
    return [entry for _, entry in emitted]


def _cursor_entry_is_duplicate(entry, seen, cursor_state=None):
    """Compatibility wrapper around the persistent Cursor policy."""
    seen.setdefault("ids", set())
    seen.setdefault("entries", [])
    seen.setdefault("legacy", {})
    if entry.get("snapshot_observation") is None:
        return _cursor_legacy_entry_is_duplicate(entry, seen)
    if cursor_state is None:
        cursor_state = seen.get("_cursor_policy_state")
        if cursor_state is None:
            cursor_state = _cursor_empty_policy_state()
            seen["_cursor_policy_state"] = cursor_state
    emitted = _cursor_capture_cursor_entries([entry], seen, cursor_state)
    return not emitted


def _cursor_load_store(db_path):
    """Load the raw records and headers from one Cursor store."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return None
    con = None
    try:
        con = sqlite3.connect(_readonly_sqlite_uri(db_path), uri=True)
        con.row_factory = sqlite3.Row
        try:
            records = {
                row["key"]: row["value"]
                for row in con.execute("SELECT key, value FROM cursorDiskKV")
            }
        except sqlite3.DatabaseError as exc:
            if _cursor_sqlite_missing_table(exc):
                return None
            # A decoding or query failure is not an empty store. Preserve it
            # as a veto so another store cannot authorize attribution.
            return _CURSOR_INVALID_STORE
        except UnicodeError:
            return _CURSOR_INVALID_STORE
        # workspaceMetadata.entries lives in ItemTable, not cursorDiskKV.
        try:
            for row in con.execute(
                    "SELECT key, value FROM ItemTable "
                    "WHERE key = 'workspaceMetadata.entries'"):
                records[row["key"]] = row["value"]
        except sqlite3.DatabaseError as exc:
            if not _cursor_sqlite_missing_table(exc):
                return _CURSOR_INVALID_STORE
        except UnicodeError:
            return _CURSOR_INVALID_STORE
        headers = {}
        try:
            for row in con.execute("SELECT * FROM composerHeaders"):
                header = dict(row)
                headers[header.get("composerId")] = header
        except sqlite3.DatabaseError as exc:
            if not _cursor_sqlite_missing_table(exc):
                return _CURSOR_INVALID_STORE
        except UnicodeError:
            return _CURSOR_INVALID_STORE
        return records, headers
    except sqlite3.DatabaseError as exc:
        if _cursor_sqlite_missing_table(exc):
            return None
        return _CURSOR_INVALID_STORE
    except UnicodeError:
        return _CURSOR_INVALID_STORE
    finally:
        if con is not None:
            con.close()


def _cursor_snapshot_entry(data, header, composer_id, store_id=None,
                           worktree=None):
    """Build one normalized snapshot entry from a raw Cursor observation."""
    context = data["contextTokensUsed"]
    digest = _cursor_snapshot_digest(data)
    entry = make_entry(
        source="cursor",
        task=None,
        session=composer_id,
        message=f"{composer_id}:{digest}",
        agent="unknown",
        model="unknown",
        provider="unknown",
        tokens={"input": context, "output": 0,
                "cache_read": 0, "cache_write": 0},
        ts=_cursor_timestamp(data, header),
        status="estimated",
    )
    entry["granularity"] = "snapshot"
    entry["snapshot_observation"] = _cursor_observation_digest(
        data, digest, header)
    if worktree is not None:
        entry["snapshot_worktree"] = str(worktree)
    if store_id is not None:
        entry["snapshot_store"] = store_id
    if data.get("contextTokenLimit") is not None:
        entry["context_token_limit"] = data["contextTokenLimit"]
    return entry


def read_cursor_databases(db_paths, worktree):
    """Yield snapshots after attributing the aggregate of Cursor stores.

    Every raw composerData row participates in global conflict detection,
    including rows whose occupancy cannot be emitted. Store identity travels
    with each row so the persistent native ledger can keep independent
    semantic histories for each store/composer pair.
    """
    stores = []
    for db_path in db_paths:
        loaded = _cursor_load_store(db_path)
        if loaded is _CURSOR_INVALID_STORE:
            # SQLite TEXT decoding errors can surface as OperationalError.
            # Fail the whole attribution aggregate rather than silently
            # dropping the damaged store and trusting the remaining stores.
            return
        if loaded is not None:
            records, headers = loaded
            stores.append((str(Path(db_path).resolve()), records, headers))
    if not stores:
        return

    metadata = {}
    conversations = {}
    for store_id, records, headers in stores:
        if not _cursor_merge_workspace_metadata(metadata, records):
            # Workspace metadata is shared attribution evidence. A damaged row
            # vetoes the aggregate, including a single-store read, instead of
            # letting valid rows from another store authorize a guess.
            return
        for key, value in records.items():
            if not isinstance(key, str) or not key.startswith("composerData:"):
                continue
            data = _cursor_json(value)
            # Malformed rows still belong to their composer group. They have
            # no attributable identifiers themselves, but must not disappear
            # before another store's conflicting row is considered. Invalid
            # UTF-8 is retained as an invalid observation for the same reason.
            if data is None:
                data = {}
            composer_id = key.split(":", 1)[1]
            conversations.setdefault(composer_id, []).append(
                (store_id, data, headers.get(composer_id, {})))

    for composer_id, observations in conversations.items():
        # Do this for all rows before looking at contextTokensUsed. Invalid
        # occupancy is an emission concern, not evidence that a conflicting
        # workspace can be ignored.
        details = [
            _cursor_workspace_details(data, header, metadata)
            for _, data, header in observations
        ]
        paths = [path for detail in details for path in detail["paths"]]
        workspace_ids = [
            workspace_id for detail in details
            for workspace_id in detail["workspace_ids"]
            if workspace_id is not None
        ]
        valid = all(detail["valid"] for detail in details)
        if _cursor_paths_conflict(paths):
            valid = False
        if len({str(workspace_id) for workspace_id in workspace_ids}) > 1:
            valid = False
        if not valid:
            continue

        for (store_id, data, header), detail in zip(observations, details):
            context = data.get("contextTokensUsed")
            if not _finite_number(context) or context < 0:
                continue
            if not any(_cursor_path_matches(path, worktree)
                       for path in detail["paths"]):
                continue
            yield _cursor_snapshot_entry(
                data, header, composer_id, store_id=store_id,
                worktree=worktree)


def read_cursor(db_path, worktree):
    """Compatibility wrapper for reading one Cursor store."""
    yield from read_cursor_databases([db_path], worktree)


# --- VS Code Copilot Chat reader ---------------------------------------------

def default_vscode_sessions():
    return (Path.home() / ".vscode-server-insiders" / "data" /
            "agentSessionData")


def default_copilot_session_state():
    return Path.home() / ".copilot" / "session-state"


def _vscode_json_value(value):
    if isinstance(value, (bytes, memoryview)):
        try:
            value = bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str):
        try:
            return _load_json_strict(value)
        except json.JSONDecodeError:
            # Metadata also contains plain strings such as file URIs.
            return value
        except (ValueError, TypeError):
            # Oversized integers and non-finite exponent literals are
            # syntactically JSON numbers but invalid for this schema.
            return None
    return value


def _vscode_canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      default=str, allow_nan=False)


def _vscode_hash(value):
    return hashlib.sha256(_vscode_canonical(value).encode()).hexdigest()


def _vscode_identity_scalar(value):
    return isinstance(value, (str, int, float)) and \
        not isinstance(value, bool)


def _vscode_valid_accounting_id(value):
    """Whether value is the canonical SHA-256 accounting message ID."""
    if not isinstance(value, str) or not value.startswith("accounting:"):
        return False
    digest = value[len("accounting:"):]
    return len(digest) == 64 and all(
        char in "0123456789abcdefABCDEF" for char in digest)


def _vscode_canonical_accounting_id(value):
    """Return the lowercase comparison/emission form of an accounting ID."""
    if not _vscode_valid_accounting_id(value):
        return None
    return "accounting:" + value[len("accounting:"):].lower()


def _vscode_record_accounting(record):
    """Return a consistent lowercase accounting ID from a ledger record."""
    if not isinstance(record, dict):
        return None
    stored_accounting = record.get("accounting")
    message = record.get("message")
    if stored_accounting is None:
        accounting = _vscode_canonical_accounting_id(message)
    else:
        accounting = _vscode_canonical_accounting_id(stored_accounting)
    if accounting is None:
        return None
    if message is not None and \
            _vscode_canonical_accounting_id(message) != accounting:
        return None
    return accounting


def _vscode_entry_schema_valid(entry):
    """Validate the emitted VS Code schema without coercing bad JSON types."""
    if not isinstance(entry, dict):
        return False
    if not isinstance(entry.get("v"), int) or \
            isinstance(entry.get("v"), bool) or \
            entry["v"] != SCHEMA_VERSION:
        return False
    for field in ("ts", "source", "session", "message", "agent", "model",
                  "provider"):
        if not isinstance(entry.get(field), str):
            return False
    if entry.get("source") != "vscode" or not entry["session"]:
        return False
    accounting = entry.get("message")
    if _vscode_canonical_accounting_id(accounting) != accounting:
        return False
    if "task" in entry and entry["task"] is not None and \
            not isinstance(entry["task"], str):
        return False
    tokens = entry.get("tokens")
    if not isinstance(tokens, dict):
        return False
    for field in TOKEN_FIELDS:
        value = tokens.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
    for field in ("reasoning_tokens", "duration_ms", "ttft_ms"):
        if field in entry and entry[field] is not None:
            value = entry[field]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False
    for field in ("status", "native_turn_id", "vscode_enrichment", "ts_basis"):
        if field in entry and entry[field] is not None and \
                not isinstance(entry[field], str):
            return False
    return True


def _vscode_timestamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return epoch_to_iso(value)
    if not isinstance(value, str) or not value:
        return None
    parsed = parse_iso(value)
    if parsed is not None:
        return epoch_to_iso(parsed)
    return epoch_to_iso(value)


_VSCODE_PROVIDER_KEYS = {
    "defaultChatProviderData", "agentHost.chatProviderData",
}
_VSCODE_WORKING_KEYS = {
    "copilot.workingDirectory", "copilot.workingDirectories",
}
_VSCODE_AGENT_KEYS = {
    "agentHost.sessionWorkingDirectories",
    "agentHost.chatWorkingDirectories",
}


def _vscode_metadata_kind(key):
    if not isinstance(key, str):
        return None
    if key in _VSCODE_PROVIDER_KEYS:
        return "provider"
    if key == "copilot.worktree.path":
        return "worktree"
    if key in _VSCODE_WORKING_KEYS:
        return "working"
    if key in _VSCODE_AGENT_KEYS:
        return "agent"
    return None


def _vscode_turn_provider_sdks(metadata, turn_id):
    """Return SDKs only from provider rows explicit for this native turn."""
    if turn_id is None:
        return set()
    provider_items = [
        item for item in metadata
        if isinstance(item, dict)
        and item.get("turn_id") is not None
        and _identity_key(item.get("turn_id")) == _identity_key(turn_id)
        and isinstance(item.get("key"), str)
        and item.get("key") in _VSCODE_PROVIDER_KEYS
    ]
    _, provider_sdks = _vscode_metadata_paths(provider_items)
    return provider_sdks


def _vscode_workspace_metadata_for_record(record, metadata, db_sdks,
                                          has_turn_id=False):
    """Associate metadata without hiding ambiguous workspace signals.

    Databases without a ``turn_id`` column retain the legacy database/session
    scoped interpretation. In a turn-aware database, only a non-NULL row that
    exactly matches the native turn is turn-specific evidence. NULL rows cannot
    authorize one another or authorize companion fallback.
    """
    turn_id = record["turn_id"]
    sdk = record["sdk"]
    if has_turn_id:
        exact_workspace = []
        unscoped_workspace = []
        unscoped_provider = False
        other_turn_workspace = False
        for item in metadata:
            if not isinstance(item, dict):
                continue
            kind = _vscode_metadata_kind(item.get("key"))
            item_turn = item.get("turn_id")
            if kind == "provider":
                if item_turn is None:
                    unscoped_provider = True
                continue
            if kind not in {"worktree", "working", "agent"}:
                continue
            if item_turn is not None and \
                    _identity_key(item_turn) != _identity_key(turn_id):
                if turn_id is None:
                    other_turn_workspace = True
                continue
            if item_turn is None:
                unscoped_workspace.append(item)
            else:
                exact_workspace.append(item)

        # An exact workspace row is sufficient for this turn. In particular,
        # an unrelated unscoped provider row must not veto it. Without an exact
        # workspace row, NULL metadata is ambiguity, not permission to use the
        # companion log directory as a fallback.
        if exact_workspace:
            invalid = set()
            paths, _ = _vscode_metadata_paths(exact_workspace, invalid=invalid)
            return paths, bool(invalid or unscoped_workspace or
                               other_turn_workspace)
        ambiguous = bool(unscoped_workspace or unscoped_provider or
                         other_turn_workspace)
        paths = {"worktree": set(), "working": set(), "agent": set()}
        return paths, ambiguous

    # Legacy databases have only database/session-scoped metadata. Preserve
    # the established single-SDK association rule for those databases.
    turn_metadata = []
    ambiguous = False
    for item in metadata:
        if not isinstance(item, dict):
            continue
        item_turn = item.get("turn_id")
        if item_turn is not None and \
                _identity_key(item_turn) != _identity_key(turn_id):
            if turn_id is None and _vscode_metadata_kind(item.get("key")) in {
                    "worktree", "working", "agent"}:
                ambiguous = True
            continue
        turn_metadata.append(item)
    invalid = set()
    _, provider_sdks = _vscode_metadata_paths(
        turn_metadata, invalid=invalid)
    if invalid:
        # Legacy provider metadata has no turn anchor with which to disprove
        # or confirm the association. A malformed provider row therefore vetoes
        # attribution instead of authorizing an unscoped workspace path.
        return {"worktree": set(), "working": set(), "agent": set()}, True
    single_sdk = len(db_sdks) == 1
    matching_provider = (
        len(provider_sdks) == 1 and sdk in provider_sdks)
    applicable = []
    for item in turn_metadata:
        kind = _vscode_metadata_kind(item.get("key"))
        if kind in (None, "provider"):
            continue
        if item.get("turn_id") is not None:
            applicable.append(item)
        elif single_sdk and (not provider_sdks or matching_provider):
            applicable.append(item)
        else:
            ambiguous = True
    invalid = set()
    paths, _ = _vscode_metadata_paths(applicable, invalid=invalid)
    if invalid:
        ambiguous = True
    return paths, ambiguous


def _vscode_metadata_paths(metadata, invalid=None):
    """Extract workspace signals and SDK associations from metadata rows.

    ``invalid`` optionally collects keys whose known workspace or provider
    value is malformed. Callers use that as an ambiguity signal rather than
    silently treating malformed metadata as absent.
    """
    paths = {"worktree": set(), "working": set(), "agent": set()}
    provider_sdks = set()
    provider_keys = _VSCODE_PROVIDER_KEYS
    working_keys = _VSCODE_WORKING_KEYS
    agent_keys = _VSCODE_AGENT_KEYS
    for item in metadata:
        if not isinstance(item, dict):
            continue
        key = item.get("key")
        if not isinstance(key, str):
            continue
        value = item.get("value")
        parsed = _vscode_json_value(value)
        if key in provider_keys:
            if isinstance(parsed, dict) and \
                    isinstance(parsed.get("sdkSessionId"), str) and \
                    parsed["sdkSessionId"]:
                provider_sdks.add(parsed["sdkSessionId"])
            elif invalid is not None:
                invalid.add(key)
            continue
        if key == "copilot.worktree.path":
            destination = paths["worktree"]
        elif key in working_keys:
            destination = paths["working"]
        elif key in agent_keys:
            destination = paths["agent"]
        else:
            continue
        values = parsed if isinstance(parsed, list) else [parsed]
        if not values and invalid is not None:
            invalid.add(key)
        for value_item in values:
            value_item = _vscode_json_value(value_item)
            path = _cursor_uri_path(
                value_item if isinstance(value_item, dict) else value_item)
            if path:
                destination.add(path)
            elif invalid is not None:
                invalid.add(key)
    return paths, provider_sdks


def _vscode_read_database(path):
    """Read native rows, turn anchors, and schema-tolerant metadata."""
    con = None
    try:
        con = sqlite3.connect(_readonly_sqlite_uri(path), uri=True)
        tables = {row[0] for row in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "turn_usage" not in tables:
            return []
        metadata = []
        has_turn_id = False
        if "session_metadata" in tables:
            columns = {row[1] for row in con.execute(
                "PRAGMA table_info(session_metadata)")}
            has_turn_id = "turn_id" in columns
            turn_column = "turn_id" if has_turn_id else "NULL AS turn_id"
            metadata = [
                {"key": key, "value": value, "turn_id": turn_id}
                for key, value, turn_id in con.execute(
                    f"SELECT key, value, {turn_column} FROM session_metadata")
            ]
        turns = {}
        if "turns" in tables:
            turn_columns = {row[1] for row in con.execute(
                "PRAGMA table_info(turns)")}
            if "id" in turn_columns and "event_id" in turn_columns:
                for rid, turn_id, event_id in con.execute(
                        "SELECT rowid, id, event_id FROM turns ORDER BY rowid"):
                    turns[_identity_key(turn_id)] = {
                        "rowid": rid, "event_id": event_id,
                    }
        records = []
        for rid, turn_id, raw in con.execute(
                "SELECT rowid, turn_id, usage FROM turn_usage ORDER BY rowid"):
            usage = _vscode_json_value(raw)
            if not isinstance(usage, dict):
                continue
            meta = usage.get("_meta")
            if not isinstance(meta, dict):
                continue
            model_call = meta.get("vscode.modelCall")
            if not isinstance(model_call, dict):
                continue
            sdk = model_call.get("sdkSessionId")
            if sdk is None or sdk == "":
                provider_sdks = _vscode_turn_provider_sdks(metadata, turn_id)
                if len(provider_sdks) == 1:
                    sdk = next(iter(provider_sdks))
            service = model_call.get("serviceRequestId")
            if not isinstance(sdk, str) or not sdk or \
                    not isinstance(service, str) or not service:
                continue
            records.append({
                "db": path, "rid": rid, "turn_id": turn_id,
                "usage": usage, "modelCall": model_call,
                "sdk": sdk, "service": service,
                "anchor": turns.get(_identity_key(turn_id)),
            })
        db_sdks = {record["sdk"] for record in records}
        for record in records:
            record["workspace_paths"], record["workspace_ambiguous"] = \
                _vscode_workspace_metadata_for_record(
                    record, metadata, db_sdks, has_turn_id=has_turn_id)
        return records
    except sqlite3.OperationalError as exc:
        if str(exc).startswith("no such table:"):
            return []
        raise MetricsSourceError(str(exc)) from exc
    except sqlite3.DatabaseError as exc:
        raise MetricsSourceError(str(exc)) from exc
    except OSError as exc:
        raise MetricsSourceError(str(exc)) from exc
    finally:
        if con is not None:
            con.close()


_VSCODE_CONFLICT = object()


def _vscode_group_workspace(records):
    """Return one unambiguous native workspace path, or a conflict sentinel."""
    if any(record.get("workspace_ambiguous") for record in records):
        return _VSCODE_CONFLICT
    explicit, working, agent = set(), set(), set()
    for record in records:
        paths = record["workspace_paths"]
        explicit.update(paths["worktree"])
        working.update(paths["working"])
        agent.update(paths["agent"])
    paths = explicit | working | agent
    if not paths:
        return None
    # Every signal must be compatible, even when a higher-priority signal is
    # present. Otherwise an explicit path could hide a disjoint agent path.
    if _cursor_paths_conflict(paths):
        return _VSCODE_CONFLICT
    # An explicit worktree signal takes precedence over a compatible parent
    # working directory. Nested signals are compatible; disjoint ones were
    # rejected above.
    selected = explicit or working or agent
    return max(selected, key=lambda path: len(_cursor_comparison_path(path)))


def _vscode_native_groups(records):
    grouped = {}
    for record in records:
        grouped.setdefault((record["sdk"], record["service"]), []).append(record)
    groups = {}
    stable_fields = (
        "inputTokens", "outputTokens", "cacheReadTokens", "model",
        "providerCallId",
    )
    for key, items in grouped.items():
        # Replicated snapshots are safe to collapse only when the stable
        # per-call fields and native turn identity agree. Full payload hashes
        # are intentionally not used: aggregate fields can vary by snapshot.
        turn_ids = {
            _identity_key(item.get("turn_id")) for item in items
        }
        if len(turn_ids) != 1:
            continue
        # A missing anchor is unknown, not a conflicting anchor. Replicated
        # rows may have different schema versions; only differing non-null
        # anchors invalidate the group.
        anchors = set()
        for item in items:
            anchor = item.get("anchor")
            if isinstance(anchor, dict) and anchor.get("event_id") is not None:
                anchors.add(_identity_key(anchor.get("event_id")))
        if len(anchors) > 1:
            continue
        if any(len({_vscode_canonical(item["modelCall"].get(field))
                    for item in items}) != 1 for field in stable_fields):
            continue
        items = sorted(items, key=lambda item: (str(item["db"]), item["rid"]))
        groups[key] = {
            "record": items[0], "records": items,
            "workspace": _vscode_group_workspace(items),
        }
    return groups


def _vscode_companion_index(state_root):
    """Index every companion log by service ID and accounting identity."""
    index = {"by_service": {}}
    state_root = Path(state_root)
    if not state_root.is_dir():
        return index
    for path in sorted(state_root.rglob("events.jsonl")):
        log = {"path": path, "sources": set(), "context_changed": False,
               "unattributed_usage": False}
        for _, record in _iter_jsonl_file(path):
            record_type = record.get("type")
            if record_type in ("session.resume", "session.context_changed"):
                log["context_changed"] = True
            if record_type != "session.usage_record":
                continue
            data = record.get("data")
            usage = data.get("usage") if isinstance(data, dict) else None
            if not isinstance(usage, dict):
                log["unattributed_usage"] = True
                continue
            accounting = usage.get("accounting")
            if not isinstance(accounting, dict):
                log["unattributed_usage"] = True
                continue
            triple = (accounting.get("sourceSessionId"),
                      accounting.get("sequence"), accounting.get("usageId"))
            if not isinstance(triple[0], str) or not triple[0] or \
                    isinstance(triple[1], bool) or \
                    not isinstance(triple[1], int) or \
                    not isinstance(triple[2], str) or not triple[2]:
                log["unattributed_usage"] = True
                continue
            service = usage.get("serviceRequestId")
            if not isinstance(service, str) or not service:
                log["unattributed_usage"] = True
                continue
            log["sources"].add(triple[0])
            entry = {"log": log, "record": record, "triple": triple}
            index["by_service"].setdefault(service, []).append(entry)
    return index


def _vscode_companion_fingerprint(record):
    """Ignore only the known replicated cost field when comparing copies."""
    payload = dict(record)
    data = record.get("data")
    data = dict(data) if isinstance(data, dict) else {}
    usage = data.get("usage")
    usage = dict(usage) if isinstance(usage, dict) else {}
    usage.pop("cost", None)
    data["usage"] = usage
    payload["data"] = data
    return _vscode_hash(payload)


def _vscode_exact_candidate(native_group, companion_index):
    """Return one same-source accounting identity and its replicated rows."""
    native = native_group["record"]
    sdk = native["sdk"]
    service = native["service"]
    entries = [entry for entry in
               companion_index["by_service"].get(service, [])
               if entry["triple"][0] == sdk]
    if not entries:
        return None
    by_identity = {}
    for entry in entries:
        by_identity.setdefault(entry["triple"], []).append(entry)
    if len(by_identity) != 1:
        return None
    triple, copies = next(iter(by_identity.items()))
    if len({_vscode_companion_fingerprint(entry["record"])
            for entry in copies}) != 1:
        return None
    copies = sorted(copies, key=lambda entry: str(entry["log"]["path"]))
    data = copies[0]["record"].get("data")
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None
    # Exact joins must describe the same per-call values. Aggregate native
    # fields are deliberately not consulted here.
    for field in ("inputTokens", "outputTokens", "cacheReadTokens", "model"):
        native_value = native["modelCall"].get(field)
        companion_value = usage.get(field)
        if _identity_key(native_value) != _identity_key(companion_value):
            return None
        # The emitted schema requires numeric token counts and a string model.
        if field == "model":
            if not isinstance(companion_value, str):
                return None
        elif isinstance(companion_value, bool) or not isinstance(
                companion_value, (int, float)):
            return None
    return triple, copies


def _vscode_workspace_yaml_cwd(directory):
    path = Path(directory) / "workspace.yaml"
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        if not line.startswith("cwd:"):
            continue
        value = line.split(":", 1)[1].strip().strip("\"'")
        if value:
            return _cursor_uri_path(value)
    return None


def _vscode_companion_workspace(copies):
    """Use actual log context only when it is unique and time-safe."""
    logs = {str(entry["log"]["path"]): entry["log"] for entry in copies}
    paths = []
    for log in logs.values():
        # A multi-source log has no single safe cwd for this fallback. Context
        # changes are not applied retroactively to earlier usage records.
        if len(log["sources"]) != 1 or log["unattributed_usage"] or \
                log["context_changed"]:
            return None
        path = _vscode_workspace_yaml_cwd(log["path"].parent)
        if not path:
            return None
        paths.append(path)
    if len({_cursor_comparison_path(path) for path in paths}) != 1:
        return None
    return paths[0] if paths else None


def _vscode_entry(native_group, triple, copies):
    native = native_group["record"]
    record = copies[0]["record"]
    data = record.get("data")
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None
    timestamp = _vscode_timestamp(record.get("timestamp"))
    if timestamp is None:
        return None
    required = ("inputTokens", "outputTokens", "cacheReadTokens",
                "cacheWriteTokens")
    if any(not _finite_number(usage.get(field)) for field in required):
        return None
    model_call = native["modelCall"]
    duration = usage.get("duration")
    if duration is None:
        duration = model_call.get("durationMs")
    ttft = usage.get("timeToFirstTokenMs")
    if ttft is None:
        ttft = usage.get("outputTtftMs")
    if ttft is None:
        ttft = model_call.get("timeToFirstTokenMs")
    if ttft is None:
        ttft = model_call.get("outputTtftMs")
    if any(value is not None and not _finite_number(value)
           for value in (usage.get("reasoningTokens"), duration, ttft)):
        return None

    # Only absent/empty optional strings may use a fallback. Falsy booleans,
    # numbers, lists, and objects remain in the entry so schema validation
    # rejects them instead of being silently coerced into valid values.
    agent = record.get("agentId")
    if agent is None or agent == "":
        agent = model_call.get("agentId")
    if agent is None or agent == "":
        agent = "unknown"
    model = usage.get("model")
    if model is None or model == "":
        model = "unknown"
    provider_value = usage.get("provider")
    if isinstance(provider_value, dict):
        provider = provider_value.get("id")
    elif provider_value is None:
        provider = None
    else:
        provider = provider_value
    if provider is None or provider == "":
        provider = "unknown"

    turn_id = native.get("turn_id")
    if turn_id is not None and not isinstance(turn_id, str):
        return None
    entry = make_entry(
        source="vscode", task=None, session=triple[0],
        message="accounting:" + _vscode_hash(list(triple)),
        agent=agent, model=model, provider=provider,
        tokens={
            "input": usage["inputTokens"], "output": usage["outputTokens"],
            "cache_read": usage["cacheReadTokens"],
            "cache_write": usage["cacheWriteTokens"],
        },
        ts=timestamp, reasoning=usage.get("reasoningTokens"),
        duration_ms=duration, ttft_ms=ttft,
        status=usage.get("finishReason"),
    )
    entry["vscode_enrichment"] = "usage_record"
    entry["ts_basis"] = "event_timestamp"
    entry["native_turn_id"] = turn_id or ""
    if not _vscode_entry_schema_valid(entry):
        return None
    native_key = "native:" + _vscode_hash([native["sdk"], native["service"]])
    return entry, native_key, entry["message"]


def read_vscode(sessions_dir, state_root, worktree):
    """Yield ``(entry, native_key, accounting_key)`` exact usage records.

    Native groups use ``(sdkSessionId, serviceRequestId)``. Companion records
    use the accounting triple ``(sourceSessionId, sequence, usageId)``. Only
    same-source exact matches are emitted in v1; cross-source/subagent and
    checkpoint-only groups remain pending. The caller supplies a persistent
    ledger for cross-task idempotency.
    """
    sessions_dir = Path(sessions_dir)
    if not sessions_dir.is_dir():
        return
    records = []
    for path in sorted(sessions_dir.glob("*/session.db")):
        records.extend(_vscode_read_database(path))
    groups = _vscode_native_groups(records)
    companion_index = _vscode_companion_index(state_root)
    for key in sorted(groups):
        native_group = groups[key]
        candidate = _vscode_exact_candidate(native_group, companion_index)
        if candidate is None:
            continue
        triple, copies = candidate
        native_path = native_group["workspace"]
        if native_path is _VSCODE_CONFLICT:
            continue
        if native_path is None:
            native_path = _vscode_companion_workspace(copies)
        if native_path is None or not _cursor_path_matches(native_path, worktree):
            continue
        result = _vscode_entry(native_group, triple, copies)
        if result is not None:
            yield result


# --- flush -------------------------------------------------------------------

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


def _vscode_ledger_record(entry, accounting_key, task_dir, worktree, status):
    record = {
        "accounting": accounting_key,
        "message": entry["message"],
        "session": entry["session"],
        "task": entry.get("task") or task_dir.name,
        "task_dir": str(task_dir),
        "worktree": str(worktree) if worktree is not None else None,
        "status": status,
    }
    # Pending records contain the normalized row so an interrupted flush can
    # finish the append without relying on the native stores still being present.
    if status == "pending":
        record["entry"] = entry
    return record


def _vscode_mark_committed(record):
    record["status"] = "committed"
    record.pop("entry", None)


def _vscode_accounting_index(ledger):
    index = set()
    if not isinstance(ledger, dict):
        return index
    for record in ledger.values():
        accounting = _vscode_record_accounting(record)
        if accounting is not None:
            index.add(accounting)
    return index


def _vscode_task_registry_path(state_path):
    state_path = _canonical_state_path(state_path)
    if state_path is None:
        return None
    return _canonical_state_path(Path(str(state_path) + ".tasks.json"))


def _vscode_register_task(state_path, task_dir):
    """Remember task directories for recovery after state loss.

    The registry is separate from the watermark state so deleting or emptying
    the latter does not discard the locations needed to reconstruct the ledger.
    The caller holds the state-file lock while updating it.
    """
    registry_path = _vscode_task_registry_path(state_path)
    _reject_hardlinked_state(registry_path)
    tasks = []
    try:
        payload = _load_json_strict(
            registry_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("tasks"), list):
            tasks = [str(task) for task in payload["tasks"]
                     if isinstance(task, str)]
    except (OSError, ValueError):
        # Includes plain ValueError from Python's oversized-integer limit and
        # UnicodeDecodeError from damaged registry files.
        pass
    task = str(task_dir.resolve())
    if task not in tasks:
        tasks.append(task)
        tasks.sort()
        _atomic_write_json(registry_path, {"tasks": tasks})


def _vscode_registered_metrics_files(state_path):
    if state_path is None:
        return []
    registry_path = _vscode_task_registry_path(state_path)
    _reject_hardlinked_state(registry_path)
    try:
        payload = _load_json_strict(
            registry_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(payload, dict) or \
            not isinstance(payload.get("tasks"), list):
        return []
    files = []
    for task in payload["tasks"]:
        if not isinstance(task, str):
            continue
        try:
            files.append(Path(task) / "metrics.jsonl")
        except (OSError, TypeError, ValueError):
            continue
    return files


def _vscode_metrics_files(task_dir, worktree, workspace, state_path=None,
                          recover_all=False):
    """Find task metrics that can recover missing VS Code ledger identities."""
    files = set(_vscode_registered_metrics_files(state_path))
    recovery_common = None
    if recover_all:
        # Validate the recovery scope before any glob can traverse a filesystem
        # root. A pre-registry task may not be discoverable from usual layouts,
        # but an incomplete scan must never be treated as complete dedup data.
        roots = [Path(value).resolve() for value in
                 (task_dir, worktree, workspace, state_path) if value]
        if roots:
            common = roots[0]
            for root in roots[1:]:
                while not under_or_equal(root, common):
                    if common.parent == common:
                        break
                    common = common.parent
            if common.parent == common:
                raise StateFileError(
                    "cannot safely recover VS Code metrics: the common "
                    "ancestor is the filesystem root; provide a narrower "
                    "state/task layout or a persistent task registry")
            recovery_common = common

    def add(root, pattern):
        if root is None:
            return
        try:
            files.update(Path(root).glob(pattern))
        except OSError as exc:
            raise StateFileError(
                f"cannot discover VS Code metrics under {root}: {exc}") from exc

    # Explicit task directories are often siblings in tests and small tools.
    add(task_dir.parent, "*/metrics.jsonl")
    if worktree is not None:
        add(worktree, "sdlc/*/tasks/*/metrics.jsonl")
        add(worktree, "**/sdlc/*/tasks/*/metrics.jsonl")
    if workspace is not None:
        add(workspace, "sdlc/*/tasks/*/metrics.jsonl")
        add(workspace, ".mds-harness/sdlc/*/tasks/*/metrics.jsonl")
        worktrees = Path(workspace) / ".worktrees"
        for pattern in (
                "*/*/*/sdlc/*/tasks/*/metrics.jsonl",
                "*/*/sdlc/*/tasks/*/metrics.jsonl",
                "*/sdlc/*/tasks/*/metrics.jsonl"):
            add(worktrees, pattern)
    if recovery_common is not None:
        def walk_error(error):
            raise StateFileError(
                f"cannot completely discover VS Code metrics under "
                f"{recovery_common}: {error}")

        for directory, dirnames, filenames in os.walk(
                recovery_common, onerror=walk_error):
            dirnames[:] = [name for name in dirnames
                           if name not in {
                               ".git", "__pycache__", ".backup", ".versions"}]
            if "metrics.jsonl" in filenames:
                files.add(Path(directory) / "metrics.jsonl")
    return sorted((path for path in files if path.is_file()), key=str)


def _vscode_existing_accounting_rows(paths):
    """Return canonical accounting IDs with their existing metric rows."""
    rows = {}
    for path in paths:
        for _, entry in _iter_jsonl_file(path, strict=True):
            if entry.get("source") != "vscode":
                continue
            accounting = _vscode_canonical_accounting_id(entry.get("message"))
            if accounting is None:
                continue
            rows.setdefault(accounting, []).append((path, entry))
    return rows


def _vscode_recover_existing_rows(ledger, rows):
    """Reserve canonical accounting IDs found when state is absent."""
    index = _vscode_accounting_index(ledger)
    canonical_rows = {}
    for stored_accounting, items in rows.items():
        accounting = _vscode_canonical_accounting_id(stored_accounting)
        if accounting is not None:
            canonical_rows.setdefault(accounting, []).extend(items)
    for accounting, items in sorted(canonical_rows.items()):
        if accounting in index:
            continue
        path, entry = sorted(items, key=lambda pair: str(pair[0]))[0]
        if _vscode_canonical_accounting_id(entry.get("message")) != accounting:
            continue
        native_key = "recovered:" + _vscode_hash([
            entry.get("session"), accounting])
        if native_key not in ledger:
            ledger[native_key] = {
                "accounting": accounting,
                "message": accounting,
                "session": entry.get("session"),
                "task": entry.get("task") or path.parent.name,
                "task_dir": str(path.parent),
                "worktree": entry.get("task_worktree"),
                "status": "committed",
            }
        # A metrics row is evidence of the accounting identity even when an
        # existing native ledger key is malformed or belongs to another record.
        # Always reserve it before considering native-key emission.
        index.add(accounting)
    return index


def _vscode_pending_entry(record):
    """Return a safe normalized entry for a write-ahead pending record."""
    if not isinstance(record, dict):
        return None
    accounting = _vscode_record_accounting(record)
    if accounting is None:
        return None
    raw_stored = record.get("entry")
    if not isinstance(raw_stored, dict) or \
            raw_stored.get("source") != "vscode" or \
            _vscode_canonical_accounting_id(raw_stored.get("message")) != \
            accounting or not isinstance(raw_stored.get("session"), str):
        return None
    # Validate the raw types before normalization can turn them into strings.
    # The sole exception is the message ID: legacy pending rows may use
    # uppercase hex, which is canonicalized for both validation and emission.
    raw_valid = dict(raw_stored)
    raw_valid["message"] = accounting
    if not _vscode_entry_schema_valid(raw_valid):
        return None
    stored = _normalize_metrics_entry(raw_stored)
    stored["message"] = accounting
    if not _vscode_entry_schema_valid(stored):
        return None
    tokens = stored.get("tokens")
    if not isinstance(tokens, dict):
        return None
    for field in TOKEN_FIELDS:
        value = tokens.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
    return stored


def _vscode_record_owned_by(record, task_dir, worktree):
    recorded_dir = record.get("task_dir")
    if recorded_dir:
        if not isinstance(recorded_dir, (str, os.PathLike)):
            return False
        try:
            return Path(recorded_dir).resolve() == task_dir.resolve()
        except (OSError, TypeError, ValueError):
            return False
    recorded_worktree = record.get("worktree")
    if record.get("task") != task_dir.name or \
            not isinstance(recorded_worktree, str) or not recorded_worktree:
        return False
    try:
        return _cursor_comparison_path(recorded_worktree) == \
            _cursor_comparison_path(worktree)
    except (OSError, TypeError, ValueError):
        return False


def cmd_flush(args):
    if args.auto:
        resolved = resolve_task_from_cwd()
        if not resolved:
            print("no task worktree for current directory; nothing to capture")
            return 0
        task_dir, worktree = resolved
    else:
        if not args.task or not args.worktree:
            print("error: --task and --worktree are required (or use --auto)",
                  file=sys.stderr)
            return 1
        task_dir = Path(args.task).resolve()
        worktree = Path(args.worktree).resolve()
    if not task_dir.is_dir():
        print(f"error: task dir not found: {task_dir}", file=sys.stderr)
        return 1
    workspace = Path(args.workspace) if args.workspace else (
        find_workspace(worktree) or find_workspace(task_dir))
    state_path = _canonical_state_path(
        Path(args.state_file) if args.state_file
        else default_state_file(workspace) if workspace else None)
    if args.source in ("cursor", "vscode") and state_path is None and \
            not args.dry_run:
        # Native ledgers are essential for idempotency and, for VS Code,
        # cross-task deduplication. Never fall back to a task-local committed
        # sidecar. Dry runs remain read-only and do not save state.
        print(f"error: {args.source} flush requires a persistent state file; "
              "specify --state-file or run inside a workspace", file=sys.stderr)
        return 1
    try:
        if not args.dry_run and state_path is not None:
            _reject_hardlinked_state(state_path)
            with _flush_state_lock(state_path):
                return _cmd_flush_locked(
                    args, task_dir, worktree, workspace, state_path)
        return _cmd_flush_locked(
            args, task_dir, worktree, workspace, state_path)
    except (StateFileError, MetricsSourceError, MetricsValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_flush_locked(args, task_dir, worktree, workspace, state_path):
    source = args.source
    registry_missing = False
    if source == "vscode" and not args.dry_run:
        registry_missing = not _vscode_registered_metrics_files(state_path)
    state = load_state(state_path)
    state_was_empty = not state
    vscode_state = state.get("vscode")
    vscode_state_valid = isinstance(vscode_state, dict)
    vscode_ledger_valid = vscode_state_valid and isinstance(
        vscode_state.get("ledger"), dict)
    # A missing registry must still trigger discovery even when the state has
    # unrelated ledger entries. Malformed VS Code state is likewise treated as
    # missing state, rather than being allowed to crash or suppress recovery.
    recover_vscode = source == "vscode" and (
        registry_missing or state_was_empty or not vscode_state_valid or
        not vscode_ledger_valid)
    task_id = task_dir.name
    seen = load_existing_message_ids(task_dir)
    entries = []
    updated = 0
    vscode_commit = []

    if source == "opencode":
        db = Path(args.opencode_db) if args.opencode_db else default_opencode_db()
        opencode_state = _state_section(state, "opencode")
        db_state = _state_section(opencode_state, str(db))
        # Legacy watermarks were database-global: one task could advance the
        # rowid past another task's rows. Keep new watermarks per task
        # worktree. Existing metrics.jsonl message IDs provide dedup during
        # the transition, so legacy watermarks are deliberately not reused.
        worktrees = _state_section(db_state, "worktrees")
        st = _state_section(worktrees, str(worktree))
        wm_v1 = _watermark(st.get("wm_v1", 0))
        wm_v2 = _watermark(st.get("wm_v2", 0))
        new_v1, new_v2 = wm_v1, wm_v2
        latest = {}
        for gen, rid, entry in read_opencode(db, worktree, wm_v1, wm_v2):
            if gen == "v1":
                new_v1 = max(new_v1, rid)
            else:
                new_v2 = max(new_v2, rid)
            entry["task"] = task_id
            key = _entry_identity(entry)
            latest[key] = entry
        for entry in latest.values():
            if not entry_is_duplicate(entry, seen):
                entries.append(entry)
            elif not args.dry_run and \
                    _replace_existing_metric_entry(entry, seen):
                updated += 1
        if not args.dry_run:
            worktrees[str(worktree)] = {
                "wm_v1": new_v1, "wm_v2": new_v2}
    elif source == "copilot-cli":
        db = Path(args.copilot_db) if args.copilot_db else default_copilot_db()
        copilot_state = _state_section(state, "copilot-cli")
        db_state = _state_section(copilot_state, str(db))
        worktrees = _state_section(db_state, "worktrees")
        st = _state_section(worktrees, str(worktree))
        wm = _watermark(st.get("wm", 0))
        new_wm = wm
        watermark_blocked = False
        for rid, entry in read_copilot(db, worktree, wm):
            if entry is None:
                # Do not advance past an unattributed row. Later rows may be
                # emitted already, but the saved watermark stays before it.
                watermark_blocked = True
                continue
            if entry is _COPILOT_OTHER_WORKTREE:
                if not watermark_blocked:
                    new_wm = max(new_wm, rid)
                continue
            if not watermark_blocked:
                new_wm = max(new_wm, rid)
            if entry_is_duplicate(entry, seen):
                continue
            entry["task"] = task_id
            entries.append(entry)
        if not args.dry_run:
            worktrees[str(worktree)] = {"wm": new_wm}
    elif source == "vscode":
        sessions = (Path(args.vscode_sessions) if args.vscode_sessions
                    else default_vscode_sessions())
        event_state = (Path(args.copilot_session_state)
                       if args.copilot_session_state
                       else default_copilot_session_state())
        vscode_state = _state_section(state, "vscode")
        ledger = _state_section(vscode_state, "ledger")
        accounting_index = _vscode_accounting_index(ledger)
        metrics_files = _vscode_metrics_files(
            task_dir, worktree, workspace, state_path,
            recover_all=recover_vscode)
        existing_rows = _vscode_existing_accounting_rows(metrics_files)
        accounting_index = _vscode_recover_existing_rows(ledger, existing_rows)

        # Finish write-ahead records from an earlier interrupted flush. A row
        # already present anywhere is committed; otherwise only its owning task
        # may append the stored normalized entry. Other tasks keep the identity
        # reserved and therefore cannot emit a duplicate.
        for native_key, record in list(ledger.items()):
            if not isinstance(record, dict) or \
                    record.get("status") != "pending":
                continue
            accounting = _vscode_record_accounting(record)
            if accounting is None:
                continue
            if accounting in existing_rows:
                _vscode_mark_committed(record)
                continue
            if not _vscode_record_owned_by(record, task_dir, worktree):
                continue
            stored = _vscode_pending_entry(record)
            if stored is None:
                continue
            stored = dict(stored)
            stored["task"] = task_id
            if entry_is_duplicate(stored, seen):
                _vscode_mark_committed(record)
                continue
            entries.append(stored)
            vscode_commit.append(record)

        for entry, native_key, accounting_key in read_vscode(
                sessions, event_state, worktree):
            if native_key in ledger or accounting_key in accounting_index:
                continue
            if entry_is_duplicate(entry, seen):
                # A prior version may have appended the row without saving the
                # ledger. Recover the identity instead of skipping forever.
                entry["task"] = task_id
                ledger[native_key] = _vscode_ledger_record(
                    entry, accounting_key, task_dir, worktree, "committed")
                accounting_index.add(accounting_key)
                continue
            entry["task"] = task_id
            record = _vscode_ledger_record(
                entry, accounting_key, task_dir, worktree, "pending")
            ledger[native_key] = record
            accounting_index.add(accounting_key)
            entries.append(entry)
            vscode_commit.append(record)
    elif source == "cursor":
        if args.cursor_db:
            databases = [Path(args.cursor_db)]
        else:
            databases = cursor_databases()
        candidates = list(read_cursor_databases(databases, worktree))
        for candidate in candidates:
            candidate["snapshot_worktree"] = str(worktree)
        cursor_state = _cursor_task_policy_state(state, task_dir, worktree)
        for entry in _cursor_capture_cursor_entries(
                candidates, seen, cursor_state, worktree=worktree):
            # Stamp at the flush boundary too, so compatibility/legacy
            # candidates cannot bypass worktree-scoped backfill and allocation.
            entry["snapshot_worktree"] = str(worktree)
            entry["task"] = task_id
            entries.append(entry)
    elif source in ("omp", "claude-code", "grok"):
        sub = file_states_for_worktree(state, source, worktree)
        if source == "omp":
            sessions = Path(args.omp_sessions) if args.omp_sessions \
                else default_omp_sessions()
            latest = {}
            for path, entry in read_omp(sessions, worktree, sub):
                if not entry["session"]:
                    entry["session"] = path.stem.split("_", 1)[-1]
                entry["task"] = task_id
                latest[_entry_identity(entry)] = entry
            for entry in latest.values():
                if not entry_is_duplicate(entry, seen):
                    entries.append(entry)
                elif not args.dry_run and \
                        _replace_existing_metric_entry(entry, seen):
                    updated += 1
        elif source == "claude-code":
            projects = Path(args.claude_projects) if args.claude_projects \
                else default_claude_projects()
            latest = {}
            for path, entry in read_claude(projects, worktree, sub):
                entry["session"] = path.stem
                entry["task"] = task_id
                latest[_entry_identity(entry)] = entry
            for entry in latest.values():
                if not entry_is_duplicate(entry, seen):
                    entries.append(entry)
                elif not args.dry_run and \
                        _replace_existing_metric_entry(entry, seen):
                    updated += 1
        else:  # grok
            sessions = Path(args.grok_sessions) if args.grok_sessions \
                else default_grok_sessions()
            latest = {}
            for path, entry in read_grok(sessions, worktree, sub):
                entry["session"] = path.parent.name
                entry["task"] = task_id
                latest[_entry_identity(entry)] = entry
            for entry in latest.values():
                if not entry_is_duplicate(entry, seen):
                    entries.append(entry)
                elif not args.dry_run and \
                        _replace_existing_metric_entry(entry, seen):
                    updated += 1
    else:
        print(f"error: unsupported metrics source: {source}", file=sys.stderr)
        return 1

    metrics = task_dir / "metrics.jsonl"
    if source == "vscode" and not args.dry_run:
        # Write-ahead: pending identities and their normalized entries are
        # durable before the metrics append. If this save fails, no row is
        # appended and the next flush can retry safely.
        save_state(state_path, state)
        # Register only after recovery has succeeded. A root-incomplete or
        # malformed recovery must leave the registry untouched so the next
        # flush retries discovery instead of mistaking a partial result for a
        # complete one.
        _vscode_register_task(state_path, task_dir)
    if entries and not args.dry_run:
        _append_jsonl(metrics, entries)
    if source == "vscode" and not args.dry_run:
        for record in vscode_commit:
            _vscode_mark_committed(record)
    if args.json:
        print(json.dumps({
            "appended": 0 if args.dry_run else len(entries),
            "updated": 0 if args.dry_run else updated,
            "dry_run": bool(args.dry_run),
            "task": str(task_dir), "metrics": str(metrics),
        }, allow_nan=False))
    else:
        verb = "would append" if args.dry_run else "appended"
        print(f"{verb} {len(entries)} entr"
              f"{'y' if len(entries) == 1 else 'ies'} -> {metrics}")
        if updated:
            print(f"updated {updated} reconciled entr"
                  f"{'y' if updated == 1 else 'ies'}")
        if not entries and not updated:
            print("no new usage data for this worktree "
                  "(or everything was already captured)")
    if not args.dry_run:
        save_state(state_path, state)
    return 0


# --- render ------------------------------------------------------------------

def _estimate_token(entry, field="input"):
    if not isinstance(entry, dict) or not isinstance(entry.get("tokens"), dict):
        return 0
    return _token_number(entry["tokens"].get(field, 0))


def _estimate_time_key(item):
    index, entry = item
    if not isinstance(entry, dict) or not isinstance(entry.get("ts"), str):
        return (float("-inf"), index)
    parsed = parse_iso(entry.get("ts"))
    return (parsed if parsed is not None else float("-inf"), index)


def _summarize_estimates(entries):
    """Summarize cumulative snapshots without summing their occupancy.

    Each source/session conversation contributes its latest and peak context
    occupancy once. The legacy ``input``/``calls`` fields remain as
    aliases for peak occupancy and snapshot count respectively, so existing
    JSON consumers do not suddenly see a different shape.
    """
    normalized_entries = []
    for entry in entries:
        normalized = _normalize_metrics_entry(entry)
        if normalized is not None:
            normalized_entries.append(normalized)
    entries = normalized_entries
    groups = {}
    for index, entry in enumerate(entries):
        key = (_identity_text(entry.get("source") or "?"),
               _identity_text(entry.get("session") or ""))
        groups.setdefault(key, []).append((index, entry))

    by_conversation = {}
    by_source = {}
    latest_total = 0
    peak_total = 0
    for (source, session), items in groups.items():
        _, latest = max(items, key=_estimate_time_key)
        _, peak = max(items, key=lambda item: (
            _estimate_token(item[1]), item[0]))
        latest_input = _estimate_token(latest)
        peak_input = _estimate_token(peak)
        latest_total += latest_input
        peak_total += peak_input
        conversation_key = f"{source}:{session or 'unknown'}"
        by_conversation[conversation_key] = {
            "source": source,
            "session": session,
            "task": latest.get("task", ""),
            "snapshots": len(items),
            "latest_input": latest_input,
            "peak_input": peak_input,
            "latest_ts": latest.get("ts"),
            "peak_ts": peak.get("ts"),
            "context_token_limit": (latest.get("context_token_limit")
                                    if latest.get("context_token_limit") is not None
                                    else peak.get("context_token_limit")),
        }
        source_row = by_source.setdefault(source, {
            "calls": 0, "snapshots": 0, "conversations": 0,
            "input": 0, "latest_input": 0, "peak_input": 0, "output": 0,
        })
        source_row["calls"] += len(items)
        source_row["snapshots"] += len(items)
        source_row["conversations"] += 1
        # ``input`` is retained as a compatibility alias for peak occupancy;
        # neither it nor the snapshot count is a sum of cumulative values.
        source_row["input"] += peak_input
        source_row["latest_input"] += latest_input
        source_row["peak_input"] += peak_input

    return {
        "calls": len(entries), "snapshots": len(entries),
        "conversations": len(groups),
        "input": peak_total, "latest_input": latest_total,
        "peak_input": peak_total, "output": 0, "cache_read": 0,
        "cache_write": 0, "reasoning": 0,
        "by_source": by_source, "by_conversation": by_conversation,
    }


def _render_stats(entries):
    stats = {
        "calls": 0,
        "input": 0, "output": 0, "cache_read": 0, "cache_write": 0,
        "reasoning": 0,
        "by_model": {}, "by_agent": {}, "by_source": {},
        "first_ts": None, "last_ts": None,
        "estimated": _summarize_estimates([]),
    }
    normalized_entries = []
    for entry in entries:
        normalized = _normalize_metrics_entry(entry)
        if normalized is not None:
            normalized_entries.append(normalized)
    entries = normalized_entries
    estimated_entries = []
    for entry in entries:
        tokens = entry.get("tokens")
        if not isinstance(tokens, dict):
            tokens = {}
        estimated = entry.get("status") == "estimated" or \
            entry.get("granularity") == "snapshot"
        if estimated:
            estimated_entries.append(entry)
            continue
        stats["calls"] += 1
        stats["input"] += _token_number(tokens.get("input", 0))
        stats["output"] += _token_number(tokens.get("output", 0))
        stats["cache_read"] += _token_number(tokens.get("cache_read", 0))
        stats["cache_write"] += _token_number(tokens.get("cache_write", 0))
        stats["reasoning"] += _token_number(entry.get("reasoning_tokens", 0))
        ts = entry.get("ts")
        if isinstance(ts, str) and ts:
            if stats["first_ts"] is None or ts < stats["first_ts"]:
                stats["first_ts"] = ts
            if stats["last_ts"] is None or ts > stats["last_ts"]:
                stats["last_ts"] = ts
        buckets = (
            ("by_model", f"{_identity_text(entry.get('model') or '?')} "
                         f"({_identity_text(entry.get('provider') or '?')})"),
            ("by_agent", _identity_text(entry.get("agent") or "?")),
            ("by_source", _identity_text(entry.get("source") or "?")),
        )
        for bucket, key in buckets:
            row = stats[bucket].setdefault(key, {"calls": 0, "input": 0,
                                                 "output": 0})
            row["calls"] += 1
            row["input"] += _token_number(tokens.get("input", 0))
            row["output"] += _token_number(tokens.get("output", 0))
    stats["estimated"] = _summarize_estimates(estimated_entries)
    return stats


def _fmt_int(value):
    return f"{value:,}"


def render_metrics_md(task_id, stats):
    lines = [
        f"# Metrics — {task_id}", "",
        f"Rendered {iso_now()} from `metrics.jsonl` (schema v1). "
        "Tokens only — no cost computation.", "",
        "## Totals", "",
        "| calls | input | output | cache read | cache write "
        "| reasoning |",
        "| --- | --- | --- | --- | --- | --- |",
        f"| {_fmt_int(stats['calls'])} | {_fmt_int(stats['input'])} "
        f"| {_fmt_int(stats['output'])} | {_fmt_int(stats['cache_read'])} "
        f"| {_fmt_int(stats['cache_write'])} "
        f"| {_fmt_int(stats['reasoning'])} |", "",
    ]
    if stats["first_ts"]:
        lines += [f"Window: {stats['first_ts']} → {stats['last_ts']}", ""]
    estimated = stats.get("estimated", {})
    if estimated.get("calls"):
        lines += [
            "## Estimated snapshots (not included in totals)", "",
            "These are cumulative context-window estimates, not per-call "
            "token usage. Latest and peak are calculated per conversation; "
            "cumulative snapshots are never summed together.", "",
            "| source | snapshots | conversations | latest context | peak context |",
            "| --- | --- | --- | --- | --- |",
        ]
        for source, row in sorted(estimated.get("by_source", {}).items()):
            lines.append(f"| {source} | {_fmt_int(row['snapshots'])} "
                         f"| {_fmt_int(row['conversations'])} "
                         f"| {_fmt_int(row['latest_input'])} "
                         f"| {_fmt_int(row['peak_input'])} |")
        lines.append("")
    for title, bucket, header in (
            ("Per model", "by_model", "model"),
            ("Per agent", "by_agent", "agent"),
            ("Per source", "by_source", "source")):
        rows = stats[bucket]
        if not rows:
            continue
        lines += [f"## {title}", "",
                  f"| {header} | calls | input | output |",
                  "| --- | --- | --- | --- |"]
        for key, row in sorted(rows.items(), key=lambda kv: -kv[1]["input"]):
            lines.append(f"| {key} | {_fmt_int(row['calls'])} "
                         f"| {_fmt_int(row['input'])} "
                         f"| {_fmt_int(row['output'])} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _read_metrics(task_dir):
    metrics = task_dir / "metrics.jsonl"
    if not metrics.is_file():
        return None
    entries = []
    for _, raw_entry in _iter_jsonl_file(metrics, strict=True):
        entry = _normalize_metrics_entry(raw_entry)
        if entry is not None:
            entries.append(entry)
    return entries


def cmd_render(args):
    task_dir = Path(args.task).resolve()
    try:
        entries = _read_metrics(task_dir)
    except StateFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if entries is None:
        print(f"error: no metrics.jsonl in {task_dir}", file=sys.stderr)
        return 1
    stats = _render_stats(entries)
    if args.json:
        print(json.dumps(stats, indent=1, allow_nan=False))
    else:
        out = task_dir / "metrics.md"
        out.write_text(render_metrics_md(task_dir.name, stats))
        print(f"rendered {out} ({stats['calls']} actual calls, "
              f"{stats['estimated']['calls']} estimated snapshots)")
    return 0


def cmd_summary(args):
    """Print a compact, close-note-friendly summary without writing files."""
    task_dir = Path(args.task).resolve()
    try:
        entries = _read_metrics(task_dir)
    except StateFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if entries is None:
        if args.json:
            print(json.dumps({"task": task_dir.name, "captured": False,
                              "summary": "no metrics captured"}))
        else:
            print(f"{task_dir.name}: no metrics captured")
        return 0
    stats = _render_stats(entries)
    models = []
    for key, row in sorted(stats["by_model"].items()):
        models.append(f"{key}: {_fmt_int(row['input'])} in / "
                      f"{_fmt_int(row['output'])} out")
    estimated = stats["estimated"]["calls"]
    summary = (f"{task_dir.name}: {stats['calls']} actual calls; "
               f"{_fmt_int(stats['input'])} input / "
               f"{_fmt_int(stats['output'])} output tokens")
    if models:
        summary += "; " + "; ".join(models)
    if estimated:
        estimate_stats = stats["estimated"]
        summary += (
            f"; {estimated} estimated snapshot(s) excluded from actual totals "
            f"({estimate_stats['conversations']} conversation(s); latest "
            f"context {_fmt_int(estimate_stats['latest_input'])} / peak "
            f"context {_fmt_int(estimate_stats['peak_input'])})")
    if args.json:
        print(json.dumps({"task": task_dir.name, "captured": True,
                          "summary": summary, "stats": stats},
                         indent=1, allow_nan=False))
    else:
        print(summary)
    return 0


# --- doctor ------------------------------------------------------------------

def cmd_doctor(args):
    workspace = Path(args.workspace) if args.workspace \
        else find_workspace(os.getcwd())
    if not workspace:
        print("error: no workspace found from cwd "
              "(expected a `.mds-harness/` directory above)",
              file=sys.stderr)
        return 1
    report = {"workspace": str(workspace), "sources": {}, "triggers": {},
              "captured": {}, "warnings": []}
    worktrees_root = workspace / ".worktrees"
    worktrees = [p for p in worktrees_root.glob("*/*/*")
                 if p.is_dir()] if worktrees_root.is_dir() else []
    # The convention is .worktrees/<project>/<task>/<repo>. Also discover
    # legacy flat worktrees without confusing a repository directory for a task.
    if not worktrees:
        worktrees = [p for p in worktrees_root.glob("*/*")
                     if p.is_dir()] if worktrees_root.is_dir() else []
    report["worktrees"] = len(worktrees)
    stores = {
        "opencode": default_opencode_db(),
        "omp": default_omp_sessions(),
        "claude-code": default_claude_projects(),
        "copilot-cli": default_copilot_db(),
        "grok": default_grok_sessions(),
        "vscode": default_vscode_sessions(),
        "cursor": default_cursor_db(),
    }
    captured_by_source = {name: 0 for name in stores}
    for name, path in stores.items():
        report["sources"][name] = {
            "path": str(path),
            "exists": path.exists(),
        }
        if name == "cursor":
            report["sources"][name]["paths"] = [
                str(candidate) for candidate in cursor_databases()]
        if name == "vscode":
            report["sources"][name]["event_state"] = str(
                default_copilot_session_state())
    search_roots = [workspace / ".mds-harness" / "sdlc", worktrees_root]
    total, last_ts = 0, None
    seen_metrics = set()
    for root in search_roots:
        if not root.is_dir():
            continue
        if root == worktrees_root:
            # Support both the current project/task/repo convention and the
            # older flat task directories. Discovery is based on metrics files,
            # not on the number of directory levels that happen to exist.
            metrics_files = set()
            for pattern in (
                    "*/*/*/sdlc/*/tasks/*/metrics.jsonl",
                    "*/*/sdlc/*/tasks/*/metrics.jsonl",
                    "*/sdlc/*/tasks/*/metrics.jsonl"):
                metrics_files.update(root.glob(pattern))
            metrics_files = sorted(metrics_files, key=str)
        else:
            metrics_files = root.glob("*/tasks/*/metrics.jsonl")
        for metrics in metrics_files:
            if metrics in seen_metrics:
                continue
            seen_metrics.add(metrics)
            count = 0
            try:
                raw_entries = list(_iter_jsonl_file(metrics, strict=True))
            except StateFileError as exc:
                report["warnings"].append(f"{metrics}: {exc}")
                report["captured"][str(metrics)] = 0
                continue
            for _, raw_entry in raw_entries:
                entry = _normalize_metrics_entry(raw_entry)
                if entry is None:
                    continue
                count += 1
                source = entry.get("source")
                if isinstance(source, str) and source in captured_by_source:
                    captured_by_source[source] += 1
                ts = entry.get("ts")
                if isinstance(ts, str) and ts and \
                        (last_ts is None or ts > last_ts):
                    last_ts = ts
            report["captured"][str(metrics)] = count
            total += count
    report["captured_total"] = total
    report["captured_by_source"] = captured_by_source
    report["last_capture"] = last_ts
    report["triggers"]["opencode-plugin"] = (
        workspace / ".opencode" / "plugins" / "mds-metrics").is_dir()
    report["triggers"]["omp-extension"] = (
        workspace / ".omp" / "extensions" / "mds-metrics.ts").is_file()
    for name, path in stores.items():
        if path.exists() and captured_by_source[name] == 0:
            report["warnings"].append(
                f"{name}: store exists but nothing was captured for it")
    if args.json:
        print(json.dumps(report, indent=1, allow_nan=False))
    else:
        print(json.dumps(report, indent=1, allow_nan=False))
    return 0


# --- rollup ------------------------------------------------------------------

def cmd_rollup(args):
    repo = Path(args.repo).resolve() if args.repo \
        else Path(__file__).resolve().parents[3]
    found = sorted(repo.glob("sdlc/*/tasks/*/metrics.jsonl"))
    if not found:
        print(f"no metrics.jsonl found under {repo}/sdlc", file=sys.stderr)
        return 1
    all_entries, by_task, by_task_estimated = [], {}, {}
    for metrics in found:
        task_id = metrics.parent.name
        project_id = metrics.parent.parent.parent.name
        task_key = f"{project_id}/{task_id}"
        try:
            entries = _read_metrics(metrics.parent) or []
        except StateFileError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        all_entries.extend(entries)
        by_task[task_key] = sum(
            1 for entry in entries
            if entry.get("status") != "estimated" and
            entry.get("granularity") != "snapshot")
        estimated = len(entries) - by_task[task_key]
        if estimated:
            by_task_estimated[task_key] = estimated
    stats = _render_stats(all_entries)
    stats["by_task"] = by_task
    stats["by_task_estimated"] = by_task_estimated
    if args.json:
        print(json.dumps(stats, indent=1, allow_nan=False))
    else:
        print(f"rollup over {len(found)} task(s): {stats['calls']} actual "
              f"calls, input {_fmt_int(stats['input'])}, "
              f"output {_fmt_int(stats['output'])}; "
              f"{stats['estimated']['calls']} estimated snapshots excluded")
        for task_id, count in sorted(by_task.items()):
            estimated = stats["by_task_estimated"].get(task_id, 0)
            suffix = f", {estimated} estimated" if estimated else ""
            print(f"  {task_id}: {count} actual calls{suffix}")
        if args.out:
            Path(args.out).write_text(render_metrics_md("rollup", stats))
            print(f"written {args.out}")
    return 0


# --- main ----------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="mds_metrics",
        description="Capture and render LLM usage metrics per task.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_flush = sub.add_parser(
        "flush", help="capture new usage into a task's metrics.jsonl")
    p_flush.add_argument("--json", action="store_true",
                         help="JSON output")
    p_flush.add_argument(
        "--source", required=True,
        choices=("opencode", "omp", "claude-code", "copilot-cli", "grok",
                 "vscode", "cursor"))
    p_flush.add_argument("--task", help="task directory path")
    p_flush.add_argument("--worktree", help="task worktree path")
    p_flush.add_argument("--auto", action="store_true",
                         help="resolve task + worktree from the current "
                              "directory (worktree convention)")
    p_flush.add_argument("--workspace", help="workspace root (auto-detected)")
    p_flush.add_argument("--state-file",
                         help="watermark state file (auto-detected)")
    p_flush.add_argument("--opencode-db", help="override opencode.db path")
    p_flush.add_argument("--omp-sessions", help="override omp sessions dir")
    p_flush.add_argument("--claude-projects",
                         help="override claude projects dir")
    p_flush.add_argument("--copilot-db",
                         help="override copilot-cli session-store.db path")
    p_flush.add_argument("--grok-sessions",
                         help="override grok sessions dir")
    p_flush.add_argument("--vscode-sessions",
                         help="override VS Code agentSessionData dir")
    p_flush.add_argument("--copilot-session-state",
                         help="override Copilot session-state dir")
    p_flush.add_argument("--cursor-db", help="override Cursor state.vscdb path")
    p_flush.add_argument("--dry-run", action="store_true")
    p_flush.set_defaults(func=cmd_flush)

    p_render = sub.add_parser(
        "render", help="render metrics.md from metrics.jsonl")
    p_render.add_argument("--task", required=True)
    p_render.add_argument("--json", action="store_true",
                          help="JSON output")
    p_render.set_defaults(func=cmd_render)

    p_summary = sub.add_parser(
        "summary", help="print a compact per-task token summary")
    p_summary.add_argument("--task", required=True)
    p_summary.add_argument("--json", action="store_true", help="JSON output")
    p_summary.set_defaults(func=cmd_summary)

    p_doctor = sub.add_parser("doctor", help="capture health check")
    p_doctor.add_argument("--workspace",
                          help="workspace root (auto-detected)")
    p_doctor.add_argument("--json", action="store_true",
                          help="JSON output")
    p_doctor.set_defaults(func=cmd_doctor)

    p_rollup = sub.add_parser(
        "rollup", help="aggregate all task metrics (CI entry point)")
    p_rollup.add_argument("--repo",
                          help="harness repo path (default: this checkout)")
    p_rollup.add_argument("--out",
                          help="write the rendered report to this file")
    p_rollup.add_argument("--json", action="store_true",
                          help="JSON output")
    p_rollup.set_defaults(func=cmd_rollup)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())