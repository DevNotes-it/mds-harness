#!/usr/bin/env python3
"""Cursor context-window occupancy reader and policy engine."""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

from metrics_core import (
    _finite_number,
    _identity_key,
    _identity_text,
    _normalize_metrics_entry,
    epoch_to_iso,
    iso_now,
    make_entry,
    parse_iso,
)
from metrics_paths import (
    _cursor_comparison_path,
    _cursor_path_matches,
    _cursor_paths_conflict,
    _cursor_uri_path,
    _cursor_valid_uri_shape,
    _readonly_sqlite_uri,
)
from metrics_state import (
    _entry_fingerprint,
    _entry_has_id,
    _entry_identity,
    _load_json_strict,
    _normalize_metrics_entry as _normalize_state_entry,
    _state_section,
    entry_is_duplicate,
)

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
