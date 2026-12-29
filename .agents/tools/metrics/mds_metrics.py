#!/usr/bin/env python3
"""mds_metrics — capture and render LLM usage metrics per task (P8-METRICS).

Reads the ADEs' native usage stores (read-only), normalizes to the v1 schema,
and appends to each task's committed `metrics.jsonl`. No network, no cost
computation. Stdlib only (ADR 0001).

Sources:
  opencode     ~/.local/share/opencode/opencode.db  (SQLite, read-only)
  omp          ~/.omp/agent/sessions/**/*.jsonl     (session files)
  claude-code  ~/.claude/projects/<slug>/*.jsonl    (transcripts)

Commands: flush · render · doctor · rollup.  See sdlc spec:
sdlc/mds-harness/tasks/p8-metrics-cost-tracking/spec.md
"""

import argparse
import json
import os
import sqlite3
import sys
import time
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
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def epoch_to_iso(value):
    if not value:
        return None
    if value > 1e12:  # epoch milliseconds (opencode convention)
        value = value / 1000.0
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


def load_existing_message_ids(task_dir):
    """Dedup safety net: message ids already present in metrics.jsonl."""
    ids = set()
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
    return ids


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
            message=row["mid"] or "",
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
                   sm.data AS data, sv.directory AS dir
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
                message=record.get("id") or "",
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
                    message=message.get("id") or record.get("uuid") or "",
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
            key = (entry["source"], entry["session"], entry["message"])
            if key in seen:
                continue
            seen.add(key)
            entry["task"] = task_id
            entries.append(entry)
        if not args.dry_run:
            worktrees[str(worktree)] = {
                "wm_v1": new_v1, "wm_v2": new_v2}
    else:
        sub = state.setdefault(source, {}).setdefault("files", {})
        if source == "omp":
            sessions = Path(args.omp_sessions) if args.omp_sessions \
                else default_omp_sessions()
            for path, entry in read_omp(sessions, worktree, sub):
                if not entry["session"]:
                    entry["session"] = path.stem.split("_", 1)[-1]
                key = (entry["source"], entry["session"], entry["message"])
                if key in seen:
                    continue
                seen.add(key)
                entry["task"] = task_id
                entries.append(entry)
        else:  # claude-code
            projects = Path(args.claude_projects) if args.claude_projects \
                else default_claude_projects()
            for path, entry in read_claude(projects, worktree, sub):
                entry["session"] = path.stem
                key = (entry["source"], entry["session"], entry["message"])
                if key in seen:
                    continue
                seen.add(key)
                entry["task"] = task_id
                entries.append(entry)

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

def _render_stats(entries):
    stats = {
        "calls": len(entries),
        "input": 0, "output": 0, "cache_read": 0, "cache_write": 0,
        "reasoning": 0,
        "by_model": {}, "by_agent": {}, "by_source": {},
        "first_ts": None, "last_ts": None,
    }
    for entry in entries:
        tokens = entry.get("tokens") or {}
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


def cmd_render(args):
    task_dir = Path(args.task).resolve()
    metrics = task_dir / "metrics.jsonl"
    if not metrics.is_file():
        print(f"error: no metrics.jsonl in {task_dir}", file=sys.stderr)
        return 1
    entries = []
    for line in metrics.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    stats = _render_stats(entries)
    if args.json:
        print(json.dumps(stats, indent=1))
    else:
        out = task_dir / "metrics.md"
        out.write_text(render_metrics_md(task_dir.name, stats))
        print(f"rendered {out} ({stats['calls']} calls)")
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
    report["worktrees"] = len(worktrees)
    stores = {
        "opencode": default_opencode_db(),
        "omp": default_omp_sessions(),
        "claude-code": default_claude_projects(),
    }
    for name, path in stores.items():
        report["sources"][name] = {
            "path": str(path),
            "exists": path.exists(),
        }
    search_roots = [workspace / ".mds-harness" / "sdlc", worktrees_root]
    total, last_ts = 0, None
    for root in search_roots:
        if not root.is_dir():
            continue
        for metrics in root.glob("*/tasks/*/metrics.jsonl"):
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
                ts = entry.get("ts")
                if ts and (last_ts is None or ts > last_ts):
                    last_ts = ts
            report["captured"][str(metrics)] = count
            total += count
    report["captured_total"] = total
    report["last_capture"] = last_ts
    report["triggers"]["opencode-plugin"] = (
        workspace / ".opencode" / "plugins" / "mds-metrics").is_dir()
    report["triggers"]["omp-extension"] = (
        workspace / ".omp" / "extensions" / "mds-metrics.ts").is_file()
    for name, path in stores.items():
        if not path.exists():
            continue
        if total == 0:
            report["warnings"].append(
                f"{name}: store exists but nothing was ever captured")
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
    all_entries, by_task = [], {}
    for metrics in found:
        task_id = metrics.parent.name
        entries = []
        for line in metrics.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        all_entries.extend(entries)
        by_task[task_id] = len(entries)
    stats = _render_stats(all_entries)
    stats["by_task"] = by_task
    if args.json:
        print(json.dumps(stats, indent=1))
    else:
        print(f"rollup over {len(found)} task(s): {stats['calls']} calls, "
              f"input {_fmt_int(stats['input'])}, "
              f"output {_fmt_int(stats['output'])}")
        for task_id, count in sorted(by_task.items()):
            print(f"  {task_id}: {count} calls")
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
    p_flush.add_argument("--source", required=True,
                         choices=("opencode", "omp", "claude-code"))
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
    p_flush.add_argument("--dry-run", action="store_true")
    p_flush.set_defaults(func=cmd_flush)

    p_render = sub.add_parser(
        "render", help="render metrics.md from metrics.jsonl")
    p_render.add_argument("--task", required=True)
    p_render.add_argument("--json", action="store_true",
                          help="JSON output")
    p_render.set_defaults(func=cmd_render)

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