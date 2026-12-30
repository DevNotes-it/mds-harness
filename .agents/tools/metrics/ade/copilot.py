#!/usr/bin/env python3
"""Copilot CLI SQLite usage reader."""

import sqlite3
from pathlib import Path

from metrics_core import (
    MetricsSourceError,
    _watermark,
    make_entry,
    normalize_timestamp,
)
from metrics_paths import _readonly_sqlite_uri, under_or_equal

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
