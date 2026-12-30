#!/usr/bin/env python3
"""OpenCode V1/V2 native usage reader."""

import sqlite3
from pathlib import Path

from metrics_core import (
    MetricsSourceError,
    _finite_number,
    _time_number,
    _valid_token_values,
    _watermark,
    epoch_to_iso,
    iso_now,
    make_entry,
    normalize_timestamp,
)
from metrics_paths import _readonly_sqlite_uri, under_or_equal
from metrics_state import _load_json_strict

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
