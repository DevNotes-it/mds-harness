#!/usr/bin/env python3
"""Metrics aggregation and Markdown reporting."""


from metrics_core import (
    _identity_text,
    _normalize_metrics_entry,
    _token_number,
    iso_now,
    parse_iso,
)
from metrics_state import StateFileError, _iter_jsonl_file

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
