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
  grok         ~/.grok/sessions/**/updates.jsonl   (TUI turn updates)
  cursor       state.vscdb                         (estimated snapshots)

Commands: flush · render · summary · doctor · rollup.  See sdlc spec:
sdlc/mds-harness/tasks/p8-metrics-cost-tracking/spec.md
"""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
from urllib.parse import unquote, urlparse
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

# --- schema -----------------------------------------------------------------

REQUIRED_FIELDS = (
    "v", "ts", "source", "task", "session", "message", "agent", "model",
    "provider", "tokens",
)
TOKEN_FIELDS = ("input", "output", "cache_read", "cache_write")


def make_entry(source, task, session, message, agent, model, provider,
               tokens, ts, reasoning=None, duration_ms=None, ttft_ms=None,
               status=None):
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
        "tokens": {k: tokens.get(k, 0) for k in TOKEN_FIELDS},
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
    except (TypeError, ValueError):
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


def load_state(path):
    if path and path.is_file():
        try:
            return json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_state(path, state):
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
    tmp.replace(path)


def file_states_for_worktree(state, source, worktree):
    """Return JSONL offsets scoped to one task worktree.

    Legacy offsets were global by file path. A flush for one task could therefore
    consume another task's files before that task was ever flushed. Ignore those
    legacy offsets; existing message IDs provide deduplication during migration.
    """
    source_state = state.setdefault(source, {})
    worktrees = source_state.setdefault("worktrees", {})
    task_state = worktrees.setdefault(str(worktree), {})
    return task_state.setdefault("files", {})


def _entry_fingerprint(entry):
    """Return a stable fingerprint for legacy entries with empty IDs.

    The old readers wrote ``message: ""`` when a native ID was unavailable.
    Compare all normalized usage fields except the ID, task, and capture time;
    counts are consumed one-for-one so identical records are not collapsed.
    """
    payload = {key: value for key, value in entry.items()
               if key not in {"message", "task", "ts"}}
    encoded = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def load_existing_message_ids(task_dir):
    """Load normal message IDs and legacy empty-ID fingerprints."""
    ids = set()
    legacy = {}
    metrics = task_dir / "metrics.jsonl"
    if metrics.is_file():
        for line in metrics.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("message"):
                ids.add((entry.get("source"), entry.get("session"),
                         entry.get("message")))
            else:
                fingerprint = _entry_fingerprint(entry)
                legacy[fingerprint] = legacy.get(fingerprint, 0) + 1
    return {"ids": ids, "legacy": legacy}


def entry_is_duplicate(entry, seen):
    """Check and consume one existing ID or legacy empty-ID entry."""
    key = (entry["source"], entry["session"], entry["message"])
    if key in seen["ids"]:
        return True
    fingerprint = _entry_fingerprint(entry)
    count = seen["legacy"].get(fingerprint, 0)
    if count:
        seen["legacy"][fingerprint] = count - 1
        seen["ids"].add(key)
        return True
    seen["ids"].add(key)
    return False


def under_or_equal(path, root):
    """True when `path` equals `root` or lives under it."""
    if not path or not root:
        return False
    path = str(Path(path).resolve())
    root = str(Path(root).resolve())
    return path == root or path.startswith(root + os.sep)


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
    """Yield (generation, rowid, entry) for assistant messages of sessions
    whose directory matches `worktree`. Handles both the V1 `message` table
    and the V2 `session_message` table; a missing table is skipped.
    Read-only connection; skips malformed rows."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return
    uri = f"file:{db_path}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row

    def parse(data):
        tokens = data.get("tokens") or {}
        if not tokens:
            return None
        cache = tokens.get("cache") or {}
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
                "input": tokens.get("input", 0),
                "output": tokens.get("output", 0),
                "cache_read": cache.get("read", 0),
                "cache_write": cache.get("write", 0),
            },
            ts=ts,
            reasoning=tokens.get("reasoning") or None,
            ttft_ms=ttft,
            duration_ms=duration,
            status=data.get("finish") or None,
        )

    try:
        # V1 generation: message + session
        query = """
            SELECT m.rowid AS rid, m.id AS mid, m.session_id AS sid,
                   m.data AS data, s.directory AS dir
            FROM message m
            LEFT JOIN session s ON s.id = m.session_id
            WHERE m.rowid > ?
            ORDER BY m.rowid
        """
        for row in con.execute(query, (wm_v1,)):
            if not row["dir"] or not under_or_equal(row["dir"], worktree):
                continue
            try:
                data = json.loads(row["data"])
            except (json.JSONDecodeError, TypeError):
                continue
            if data.get("role") != "assistant":
                continue
            parsed = parse(data)
            if not parsed:
                continue
            t = data.get("time")
            if isinstance(t, dict):
                t = t.get("completed") or t.get("created")
            ts = epoch_to_iso(t) if isinstance(t, (int, float)) else iso_now()
            yield "v1", row["rid"], base_entry("v1", row, data, parsed, ts)
    except sqlite3.OperationalError:
        pass  # V1 tables absent in this database

    try:
        # V2 generation: session_message + session_v2
        query = """
            SELECT sm.rowid AS rid, sm.id AS mid, sm.session_id AS sid,
                   sm.type AS type, sm.data AS data, sv.directory AS dir
            FROM session_message sm
            LEFT JOIN session_v2 sv ON sv.id = sm.session_id
            WHERE sm.rowid > ?
            ORDER BY sm.rowid
        """
        for row in con.execute(query, (wm_v2,)):
            if not row["dir"] or not under_or_equal(row["dir"], worktree):
                continue
            try:
                data = json.loads(row["data"])
            except (json.JSONDecodeError, TypeError):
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
            ts = epoch_to_iso(t.get("completed")) if t.get("completed") \
                else iso_now()
            ttft = duration = None
            if t.get("created") and t.get("firstToken"):
                ttft = t["firstToken"] - t["created"]
            if t.get("created") and t.get("completed"):
                duration = t["completed"] - t["created"]
            yield "v2", row["rid"], \
                base_entry("v2", row, data, parsed, ts, ttft, duration)
    except sqlite3.OperationalError:
        pass  # V2 tables absent in this database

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
        with path.open(errors="replace") as fh:
            for _ in range(4):
                line = fh.readline()
                if not line:
                    return None
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get("type") == "session":
                    return record.get("cwd")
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
        prev = file_states.get(key)
        if prev and (prev.get("inode") != stat.st_ino or
                     prev.get("size", 0) > stat.st_size):
            prev = None  # file replaced or truncated — restart
        offset = prev.get("offset", 0) if prev else 0
        cwd = _omp_header_cwd(path)
        if not cwd or not under_or_equal(cwd, worktree):
            file_states[key] = {"inode": stat.st_ino, "size": stat.st_size,
                                "offset": stat.st_size}
            continue
        try:
            with path.open("rb") as fh:
                fh.seek(offset)
                chunk = fh.read()
                new_offset = offset + len(chunk)
        except OSError:
            continue
        # only complete lines (a trailing partial line is re-read next flush)
        last_nl = chunk.rfind(b"\n")
        if last_nl < 0:
            continue
        complete = chunk[:last_nl + 1]
        consumed = last_nl + 1
        file_states[key] = {"inode": stat.st_ino, "size": stat.st_size,
                            "offset": offset + consumed}
        for raw in complete.splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if record.get("type") != "message":
                continue
            message = record.get("message") or {}
            if message.get("role") != "assistant":
                continue
            usage = message.get("usage") or {}
            if not usage:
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
            prev = file_states.get(key)
            if prev and (prev.get("inode") != stat.st_ino or
                         prev.get("size", 0) > stat.st_size):
                prev = None
            offset = prev.get("offset", 0) if prev else 0
            try:
                with path.open("rb") as fh:
                    fh.seek(offset)
                    chunk = fh.read()
            except OSError:
                continue
            last_nl = chunk.rfind(b"\n")
            if last_nl < 0:
                continue
            complete = chunk[:last_nl + 1]
            file_states[key] = {"inode": stat.st_ino, "size": stat.st_size,
                                "offset": offset + last_nl + 1}
            for raw in complete.splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if record.get("type") != "assistant":
                    continue
                message = record.get("message") or {}
                usage = message.get("usage") or {}
                if not usage:
                    continue
                details = usage.get("output_tokens_details") or {}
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
    """Yield ``(rowid, entry)`` for copilot-cli usage events.

    ``None`` marks a row whose session has no usable ``cwd``. The private
    ``_COPILOT_OTHER_WORKTREE`` sentinel marks a row resolved to another
    worktree. This lets the caller distinguish a late-attribution blocker from
    an ordinary row that can be skipped permanently.
    """
    db_path = Path(db_path)
    if not db_path.is_file():
        return
    con = None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        query = """
            SELECT e.rowid AS rid, e.*, s.cwd AS session_cwd
            FROM assistant_usage_events e
            LEFT JOIN sessions s ON s.id = e.session_id
            WHERE e.rowid > ?
            ORDER BY e.rowid
        """
        for row in con.execute(query, (wm,)):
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
    except sqlite3.OperationalError:
        return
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
    update = params.get("update") or {}
    if update.get("sessionUpdate") != "turn_completed":
        return []
    usage = update.get("usage") or {}
    if not usage:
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
        if not isinstance(values, dict):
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
        prev = file_states.get(key)
        if prev and (prev.get("inode") != stat.st_ino or
                     prev.get("size", 0) > stat.st_size):
            prev = None
        offset = prev.get("offset", 0) if prev else 0
        cwd = unquote(path.parent.parent.name)
        if not cwd or not under_or_equal(cwd, worktree):
            file_states[key] = {"inode": stat.st_ino, "size": stat.st_size,
                                "offset": stat.st_size}
            continue
        try:
            with path.open("rb") as fh:
                fh.seek(offset)
                chunk = fh.read()
        except OSError:
            continue
        last_nl = chunk.rfind(b"\n")
        if last_nl < 0:
            continue
        complete = chunk[:last_nl + 1]
        file_states[key] = {"inode": stat.st_ino, "size": stat.st_size,
                            "offset": offset + last_nl + 1}
        session_id = path.parent.name
        for raw in complete.splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except json.JSONDecodeError:
                continue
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


def default_cursor_db(home=None, wsl_root=None):
    configured = os.environ.get("CURSOR_STATE_DB")
    if configured:
        return Path(configured).expanduser()
    candidates = _cursor_db_candidates(home=home, wsl_root=wsl_root)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    # Return the native Linux path when nothing exists so doctor can show a
    # useful location; an explicit override remains the best option for WSL.
    return candidates[0]


def _cursor_json(value):
    if isinstance(value, (bytes, memoryview)):
        value = bytes(value).decode("utf-8", "replace")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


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
        parsed = urlparse(value)
        value = unquote(parsed.path)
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


def _cursor_path_matches(path, worktree):
    """Compare Cursor paths after normalizing Windows and WSL spellings."""
    paths = [str(path)]
    roots = [str(worktree)]
    normalized_path = _cursor_uri_path(paths[0])
    normalized_root = _cursor_uri_path(roots[0])
    if normalized_path:
        paths.append(normalized_path)
    if normalized_root:
        roots.append(normalized_root)
    return any(under_or_equal(candidate, root)
               for candidate in paths for root in roots)


def _cursor_workspace_metadata(records):
    metadata = {}
    for key, value in records.items():
        if key != "workspaceMetadata.entries":
            continue
        parsed = _cursor_json(value) or {}
        for item in parsed.get("entries") or []:
            workspace_id = item.get("workspaceId")
            if workspace_id is None:
                continue
            paths = []
            folder = _cursor_uri_path(item.get("folderUri"))
            if folder:
                paths.append(folder)
            for path_item in item.get("paths") or []:
                path = _cursor_uri_path(path_item.get("uri"))
                if path:
                    paths.append(path)
            info = item.get("worktreeInfo") or {}
            metadata[str(workspace_id)] = {
                "paths": paths, "is_worktree": info.get("isWorktree"),
            }
    return metadata


def _cursor_workspace_paths(data, header, metadata):
    header_json = _cursor_json(header.get("value")) or {}
    identifiers = [
        data.get("workspaceIdentifier"),
        header_json.get("workspaceIdentifier"),
    ]
    # An explicit empty-window marker is not evidence for any task, even if a
    # stale header happens to carry another workspace id.
    if any(isinstance(identifier, dict) and
           str(identifier.get("id")) == "empty-window"
           for identifier in identifiers) or \
            str(header.get("workspaceId")) == "empty-window":
        return []
    workspace_ids = [header.get("workspaceId")]
    workspace_ids.extend(
        identifier.get("id") for identifier in identifiers
        if isinstance(identifier, dict) and identifier.get("id") is not None)
    # Known non-worktree metadata vetoes both metadata and direct-URI
    # attribution for the same conversation. This avoids turning a stale or
    # unrelated workspace record into a task match.
    if any(str(workspace_id) in metadata and
           metadata[str(workspace_id)].get("is_worktree") is False
           for workspace_id in workspace_ids if workspace_id is not None):
        return []
    paths = []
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
        # The veto above handles known non-worktrees; unknown metadata is
        # allowed to supply paths, while explicit false values are skipped.
        if workspace.get("is_worktree") is False:
            continue
        paths.extend(workspace.get("paths") or [])
    return paths


def _cursor_timestamp(data, header):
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
    encoded = json.dumps(identity, default=str, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def read_cursor(db_path, worktree):
    """Yield estimated snapshots for attributable Cursor conversations."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return
    con = None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        records = {
            row["key"]: row["value"]
            for row in con.execute("SELECT key, value FROM cursorDiskKV")
        }
        # workspaceMetadata.entries lives in ItemTable, not cursorDiskKV.
        try:
            for row in con.execute(
                    "SELECT key, value FROM ItemTable "
                    "WHERE key = 'workspaceMetadata.entries'"):
                records[row["key"]] = row["value"]
        except sqlite3.OperationalError:
            pass
        metadata = _cursor_workspace_metadata(records)
        conversations = {}
        for key, value in records.items():
            if not key.startswith("composerData:"):
                continue
            data = _cursor_json(value)
            if data is not None:
                conversations[key.split(":", 1)[1]] = data
        headers = {}
        try:
            for row in con.execute("SELECT * FROM composerHeaders"):
                header = dict(row)
                headers[header.get("composerId")] = header
        except sqlite3.OperationalError:
            pass
        for composer_id, data in conversations.items():
            context = data.get("contextTokensUsed")
            if not isinstance(context, (int, float)) or isinstance(context, bool):
                continue
            if context < 0:
                continue
            header = headers.get(composer_id, {})
            paths = _cursor_workspace_paths(data, header, metadata)
            if not any(_cursor_path_matches(path, worktree) for path in paths):
                continue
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
            if data.get("contextTokenLimit") is not None:
                entry["context_token_limit"] = data["contextTokenLimit"]
            yield entry
    except sqlite3.OperationalError:
        return
    finally:
        if con is not None:
            con.close()


# --- flush -------------------------------------------------------------------

def _append_jsonl(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        for entry in entries:
            fh.write(json.dumps(entry, separators=(",", ":")) + "\n")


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
    state_path = (Path(args.state_file) if args.state_file
                  else default_state_file(workspace) if workspace else None)
    state = load_state(state_path)
    task_id = task_dir.name
    source = args.source
    seen = load_existing_message_ids(task_dir)
    entries = []

    if source == "opencode":
        db = Path(args.opencode_db) if args.opencode_db else default_opencode_db()
        db_state = state.setdefault("opencode", {}).setdefault(str(db), {})
        # Legacy watermarks were database-global: one task could advance the
        # rowid past another task's rows. Keep new watermarks per task
        # worktree. Existing metrics.jsonl message IDs provide dedup during
        # the transition, so legacy watermarks are deliberately not reused.
        worktrees = db_state.setdefault("worktrees", {})
        st = worktrees.get(str(worktree), {})
        wm_v1, wm_v2 = st.get("wm_v1", 0), st.get("wm_v2", 0)
        new_v1, new_v2 = wm_v1, wm_v2
        for gen, rid, entry in read_opencode(db, worktree, wm_v1, wm_v2):
            if gen == "v1":
                new_v1 = max(new_v1, rid)
            else:
                new_v2 = max(new_v2, rid)
            if entry_is_duplicate(entry, seen):
                continue
            entry["task"] = task_id
            entries.append(entry)
        if not args.dry_run:
            worktrees[str(worktree)] = {
                "wm_v1": new_v1, "wm_v2": new_v2}
    elif source == "copilot-cli":
        db = Path(args.copilot_db) if args.copilot_db else default_copilot_db()
        db_state = state.setdefault("copilot-cli", {}).setdefault(str(db), {})
        worktrees = db_state.setdefault("worktrees", {})
        st = worktrees.get(str(worktree), {})
        wm = st.get("wm", 0)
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
    elif source == "cursor":
        db = Path(args.cursor_db) if args.cursor_db else default_cursor_db()
        for entry in read_cursor(db, worktree):
            if entry_is_duplicate(entry, seen):
                continue
            entry["task"] = task_id
            entries.append(entry)
    elif source in ("omp", "claude-code", "grok"):
        sub = file_states_for_worktree(state, source, worktree)
        if source == "omp":
            sessions = Path(args.omp_sessions) if args.omp_sessions \
                else default_omp_sessions()
            for path, entry in read_omp(sessions, worktree, sub):
                if not entry["session"]:
                    entry["session"] = path.stem.split("_", 1)[-1]
                if entry_is_duplicate(entry, seen):
                    continue
                entry["task"] = task_id
                entries.append(entry)
        elif source == "claude-code":
            projects = Path(args.claude_projects) if args.claude_projects \
                else default_claude_projects()
            for path, entry in read_claude(projects, worktree, sub):
                entry["session"] = path.stem
                if entry_is_duplicate(entry, seen):
                    continue
                entry["task"] = task_id
                entries.append(entry)
        else:  # grok
            sessions = Path(args.grok_sessions) if args.grok_sessions \
                else default_grok_sessions()
            for path, entry in read_grok(sessions, worktree, sub):
                entry["session"] = path.parent.name
                if entry_is_duplicate(entry, seen):
                    continue
                entry["task"] = task_id
                entries.append(entry)
    else:
        print(f"error: unsupported metrics source: {source}", file=sys.stderr)
        return 1

    metrics = task_dir / "metrics.jsonl"
    if entries and not args.dry_run:
        _append_jsonl(metrics, entries)
    if args.json:
        print(json.dumps({"appended": 0 if args.dry_run else len(entries),
                          "dry_run": bool(args.dry_run),
                          "task": str(task_dir), "metrics": str(metrics)}))
    else:
        verb = "would append" if args.dry_run else "appended"
        print(f"{verb} {len(entries)} entr"
              f"{'y' if len(entries) == 1 else 'ies'} -> {metrics}")
        if not entries:
            print("no new usage data for this worktree "
                  "(or everything was already captured)")
    if not args.dry_run:
        save_state(state_path, state)
    return 0


# --- render ------------------------------------------------------------------

def _estimate_token(entry, field="input"):
    value = (entry.get("tokens") or {}).get(field, 0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value


def _estimate_time_key(item):
    index, entry = item
    parsed = parse_iso(entry.get("ts"))
    return (parsed if parsed is not None else float("-inf"), index)


def _summarize_estimates(entries):
    """Summarize cumulative snapshots without summing their occupancy.

    Each source/session conversation contributes its latest and peak context
    occupancy once. The legacy ``input``/``calls`` fields remain as
    aliases for peak occupancy and snapshot count respectively, so existing
    JSON consumers do not suddenly see a different shape.
    """
    groups = {}
    for index, entry in enumerate(entries):
        key = (entry.get("source", "?"), entry.get("session", ""))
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
    estimated_entries = []
    for entry in entries:
        tokens = entry.get("tokens") or {}
        estimated = entry.get("status") == "estimated" or \
            entry.get("granularity") == "snapshot"
        if estimated:
            estimated_entries.append(entry)
            continue
        stats["calls"] += 1
        stats["input"] += tokens.get("input", 0)
        stats["output"] += tokens.get("output", 0)
        stats["cache_read"] += tokens.get("cache_read", 0)
        stats["cache_write"] += tokens.get("cache_write", 0)
        stats["reasoning"] += entry.get("reasoning_tokens", 0) or 0
        ts = entry.get("ts")
        if ts:
            if stats["first_ts"] is None or ts < stats["first_ts"]:
                stats["first_ts"] = ts
            if stats["last_ts"] is None or ts > stats["last_ts"]:
                stats["last_ts"] = ts
        buckets = (
            ("by_model", f"{entry.get('model', '?')} "
                         f"({entry.get('provider', '?')})"),
            ("by_agent", entry.get("agent", "?")),
            ("by_source", entry.get("source", "?")),
        )
        for bucket, key in buckets:
            row = stats[bucket].setdefault(key, {"calls": 0, "input": 0,
                                                 "output": 0})
            row["calls"] += 1
            row["input"] += tokens.get("input", 0)
            row["output"] += tokens.get("output", 0)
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
    for line in metrics.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def cmd_render(args):
    task_dir = Path(args.task).resolve()
    entries = _read_metrics(task_dir)
    if entries is None:
        print(f"error: no metrics.jsonl in {task_dir}", file=sys.stderr)
        return 1
    stats = _render_stats(entries)
    if args.json:
        print(json.dumps(stats, indent=1))
    else:
        out = task_dir / "metrics.md"
        out.write_text(render_metrics_md(task_dir.name, stats))
        print(f"rendered {out} ({stats['calls']} actual calls, "
              f"{stats['estimated']['calls']} estimated snapshots)")
    return 0


def cmd_summary(args):
    """Print a compact, close-note-friendly summary without writing files."""
    task_dir = Path(args.task).resolve()
    entries = _read_metrics(task_dir)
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
                          "summary": summary, "stats": stats}, indent=1))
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
        "cursor": default_cursor_db(),
    }
    captured_by_source = {name: 0 for name in stores}
    for name, path in stores.items():
        report["sources"][name] = {
            "path": str(path),
            "exists": path.exists(),
        }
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
            for line in metrics.read_text().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                count += 1
                source = entry.get("source")
                if source in captured_by_source:
                    captured_by_source[source] += 1
                ts = entry.get("ts")
                if ts and (last_ts is None or ts > last_ts):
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
        print(json.dumps(report, indent=1))
    else:
        print(json.dumps(report, indent=1))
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
        entries = _read_metrics(metrics.parent) or []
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
        print(json.dumps(stats, indent=1))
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
                 "cursor"))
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