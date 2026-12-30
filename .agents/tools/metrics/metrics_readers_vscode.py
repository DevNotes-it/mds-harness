#!/usr/bin/env python3
"""VS Code Copilot Chat native reader and write-ahead ledger."""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

from metrics_core import (
    SCHEMA_VERSION,
    TOKEN_FIELDS,
    MetricsSourceError,
    _finite_number,
    _identity_key,
    _identity_text,
    _normalize_metrics_entry,
    epoch_to_iso,
    make_entry,
    parse_iso,
)
from metrics_paths import (
    _cursor_comparison_path,
    _cursor_path_matches,
    _cursor_paths_conflict,
    _cursor_uri_path,
    _readonly_sqlite_uri,
    under_or_equal,
)
from metrics_state import (
    StateFileError,
    _atomic_write_json,
    _canonical_state_path,
    _iter_jsonl_file,
    _load_json_strict,
    _reject_hardlinked_state,
)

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
