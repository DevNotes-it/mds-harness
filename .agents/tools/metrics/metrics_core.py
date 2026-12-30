#!/usr/bin/env python3
"""Shared metrics schema, validation, identity, and time helpers."""

import json
import math
from datetime import datetime, timezone

SCHEMA_VERSION = 1
class MetricsSourceError(Exception):
    """Raised when a native store cannot be read safely."""
class MetricsValueError(ValueError):
    """Raised when a native value cannot be represented in schema v1."""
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
class StateFileError(Exception):
    """Raised when a state file cannot provide safe shared identity."""
