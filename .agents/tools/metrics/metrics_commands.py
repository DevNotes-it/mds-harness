#!/usr/bin/env python3
"""Metrics CLI command implementations."""

import json
import os
import sys
from pathlib import Path

from metrics_core import (
    MetricsSourceError,
    MetricsValueError,
    StateFileError,
    _identity_text,
    _normalize_metrics_entry,
    _watermark,
)
from metrics_paths import (
    default_state_file,
    find_workspace,
    resolve_task_from_cwd,
)
from metrics_state import (
    _append_jsonl,
    _canonical_state_path,
    _entry_identity,
    _flush_state_lock,
    _iter_jsonl_file,
    _load_json_strict,
    _reject_hardlinked_state,
    _replace_existing_metric_entry,
    _state_section,
    entry_is_duplicate,
    file_states_for_worktree,
    load_existing_message_ids,
    load_state,
    save_state,
)
from metrics_reporting import (
    _fmt_int,
    _read_metrics,
    _render_stats,
    render_metrics_md,
)
from metrics_readers_claude import (
    default_claude_projects,
    read_claude,
)
from metrics_readers_copilot import (
    _COPILOT_OTHER_WORKTREE,
    default_copilot_db,
    read_copilot,
)
from metrics_readers_cursor import (
    _cursor_capture_cursor_entries,
    _cursor_task_policy_state,
    cursor_databases,
    default_cursor_db,
    read_cursor_databases,
)
from metrics_readers_grok import (
    default_grok_sessions,
    read_grok,
)
from metrics_readers_opencode import (
    default_opencode_db,
    read_opencode,
)
from metrics_readers_omp import (
    default_omp_sessions,
    read_omp,
)
from metrics_readers_vscode import (
    _vscode_accounting_index,
    _vscode_existing_accounting_rows,
    _vscode_ledger_record,
    _vscode_mark_committed,
    _vscode_metrics_files,
    _vscode_pending_entry,
    _vscode_record_accounting,
    _vscode_record_owned_by,
    _vscode_register_task,
    _vscode_recover_existing_rows,
    _vscode_registered_metrics_files,
    default_copilot_session_state,
    default_vscode_sessions,
    read_vscode,
)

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
