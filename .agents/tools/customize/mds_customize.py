#!/usr/bin/env python3
"""mds-customize: materialize and verify the effective customization set.

Deterministic tool (no agent judgment). It computes the EFFECTIVE set for the
workspace-wide layers — for every command / agent / skill / AGENTS.md path the
project customization wins over the harness default — copies it into the
workspace `.agents/`, wires each selected ADE's read directory to it, reports
which harness originals a customization overwrote, and materializes the
per-ADE metrics-capture triggers from `triggers/` (opencode plugin, omp
extension; claude-code gets a self-scoping Stop hook in
`~/.claude/settings.json`).

Precedence handled here: project customization (`customizations/`) > harness
default (`.mds-harness/.agents/`). Repo-specific customizations under
`repos-data/<repo>/` are a per-repo, read-time overlay and are NOT part of this
global materialization (a workspace holds many repositories, so one `.agents/`
cannot encode per-repo differences); the agent applies those when working inside
a specific repository.

Files it does not manage are never deleted. A `--verify` mode re-checks the
materialization and every link without changing anything, so the install setup
and the install verify step share one source of truth.

Stdlib only; runs from a git checkout with no build step.

Usage:
  # materialize the effective set + wire ADEs
  python3 mds_customize.py --harness .mds-harness --workspace .
                           [--tools opencode,claude-code] [--json] [--dry-run]
  # verify the materialization + links (changes nothing)
  python3 mds_customize.py --harness .mds-harness --workspace .
                           [--tools opencode,claude-code] [--json] --verify
"""

import argparse
import json
import os
import shutil
import shlex
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

AGENT_SUBDIRS = ("commands", "agents", "skills")
ROOT_FILE = "AGENTS.md"
# Only these top-level paths mirror customizable harness content. Anything else
# under customizations/ (e.g. the descriptive READMEs, selfimprovements/ staging)
# is structural, not a customization, and is never materialized.
CUSTOMIZABLE_TOPS = set(AGENT_SUBDIRS) | {ROOT_FILE}


def die(message, code=1):
    print(f"mds-customize: {message}", file=sys.stderr)
    sys.exit(code)


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def walk_files(root):
    """Map rel-path (forward slashes) -> abs-path for every file under root."""
    out = {}
    if not os.path.isdir(root):
        return out
    for r, _dirs, files in os.walk(root):
        for f in files:
            abs_p = os.path.join(r, f)
            out[os.path.relpath(abs_p, root).replace(os.sep, "/")] = abs_p
    return out


def compute_effective(harness_agents, customizations):
    """(effective, overridden, added): customization wins over harness.

    Only customization files under a customizable top-level path (commands/,
    agents/, skills/, AGENTS.md) are considered; descriptive / structural files
    elsewhere under customizations/ are ignored.
    """
    harness = walk_files(harness_agents)
    custom = walk_files(customizations)
    effective = dict(harness)
    overridden, added = [], []
    for rel, src in custom.items():
        if rel.split("/")[0] not in CUSTOMIZABLE_TOPS:
            continue
        (overridden if rel in effective else added).append(rel)
        effective[rel] = src
    return effective, sorted(overridden), sorted(added)


def command_names(effective):
    """Command file stems (for vscode / cursor per-command wiring)."""
    return sorted(os.path.splitext(os.path.basename(r))[0]
                  for r in effective
                  if r.startswith("commands/") and r.endswith(".md"))


# --------------------------------------------------------------------------
# materialize
# --------------------------------------------------------------------------

def top_dir_action(sub_path, top, effective):
    """Decide what to do with a managed top-level dir.

    create   - does not exist yet; create it.
    replace  - is a symlink (the old link model); remove it, make a dir.
    reuse    - is a real dir and every file inside is effective-managed.
    conflict - is a real dir with an unmanaged file, or a regular file.
    """
    if os.path.islink(sub_path):
        return "replace"
    if not os.path.exists(sub_path):
        return "create"
    if not os.path.isdir(sub_path):
        return "conflict"
    for r, dirs, files in os.walk(sub_path):
        for dirname in dirs:
            if os.path.islink(os.path.join(r, dirname)):
                return "conflict"
        for f in files:
            abs_p = os.path.join(r, f)
            rel = os.path.relpath(abs_p, sub_path).replace(os.sep, "/")
            if f"{top}/{rel}" not in effective:
                return "conflict"
    return "reuse"


def materialize(effective, agents_dir, dry_run):
    """Copy the effective set into agents_dir. Returns (copied, conflicts).

    Each top-level subdir is prepared once. A subdir is blocked (conflict) only
    when it holds an unmanaged file; every effective file under a blocked subdir
    is skipped and reported.
    """
    copied, conflicts = 0, []
    tops = sorted({rel.split("/")[0] for rel in effective
                   if rel.split("/")[0] in AGENT_SUBDIRS})
    blocked = set()
    for top in tops:
        sub_path = os.path.join(agents_dir, top)
        action = top_dir_action(sub_path, top, effective)
        if action == "conflict":
            blocked.add(top)
            conflicts.append(sub_path)
        elif not dry_run:
            if action == "replace":
                os.remove(sub_path)
            if not os.path.isdir(sub_path):
                os.makedirs(sub_path, exist_ok=True)
    for rel, src in effective.items():
        if rel.split("/")[0] in blocked:
            continue
        dest = os.path.join(agents_dir, rel)
        try:
            _assert_no_symlink_path(dest, agents_dir)
        except TriggerConflict:
            conflicts.append(dest)
            continue
        if not dry_run:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.islink(dest) or os.path.exists(dest):
                os.remove(dest)
            shutil.copy2(src, dest)
        copied += 1
    return copied, conflicts


# --------------------------------------------------------------------------
# links: expected targets, create, and check
# --------------------------------------------------------------------------

def expected_ade_links(tools, workspace, names):
    """(dest, target) pairs for the selected ADEs. Targets point at the
    workspace effective set (`.agents/`), never at the raw harness."""
    pairs = []
    for tool in tools:
        if tool == "claude-code":
            pairs.append((os.path.join(workspace, ".claude/commands"),
                          "../.agents/commands"))
        elif tool == "opencode":
            pairs.append((os.path.join(workspace, ".opencode/commands"),
                          "../.agents/commands"))
        elif tool == "vscode":
            for name in names:
                pairs.append((os.path.join(workspace, ".github/prompts",
                                           f"{name}.prompt.md"),
                              f"../../.agents/commands/{name}.md"))
        elif tool == "cursor":
            for name in names:
                pairs.append((os.path.join(workspace, ".cursor/skills", name,
                                           "SKILL.md"),
                              f"../../../.agents/commands/{name}.md"))
        # copilot-cli + omp read AGENTS.md + .agents/ directly; nothing to wire
    return pairs


def ensure_link(dest, target, dry_run):
    """Make `dest` a symlink to `target`. Returns a status string."""
    if os.path.islink(dest):
        return "ok" if os.readlink(dest) == target else "conflict"
    if os.path.exists(dest):
        return "conflict"
    if not dry_run:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.symlink(target, dest)
    return "would-create" if dry_run else "created"


def link_check(dest, target):
    """None if `dest` is a correct, non-dangling symlink; else an issue."""
    if not os.path.islink(dest):
        if os.path.exists(dest):
            return f"Not a link: {dest} (expected -> {target})"
        return f"Missing link: {dest} (expected -> {target})"
    actual = os.readlink(dest)
    if actual != target:
        return f"Wrong link target: {dest} -> {actual} (expected {target})"
    if not os.path.exists(dest):
        return f"Dangling link: {dest} -> {target}"
    return None


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------

# --- triggers (metrics capture, P8-METRICS) ----------------------------------

TRIGGER_PLUGIN_DIR = "mds-metrics"
TRIGGER_TOOLS = ("opencode", "omp", "claude-code")


class TriggerConflict(Exception):
    """A trigger destination is unsafe or contains user-managed content."""


def _assert_no_symlink_path(path, base):
    """Reject symlinks in the destination path below ``base``."""
    base = Path(base).resolve()
    candidate = Path(os.path.abspath(path))
    while True:
        if os.path.islink(candidate):
            raise TriggerConflict(
                f"refusing to write through symlink: {candidate}")
        if candidate == base or candidate.parent == candidate:
            break
        candidate = candidate.parent
    if candidate.exists() and not candidate.is_dir():
        raise TriggerConflict(f"not a directory: {candidate}")


def _safe_copy_file(src, dest, base, dry_run):
    """Copy one managed file without following a destination symlink."""
    _assert_no_symlink_path(dest, base)
    if not os.path.isfile(src):
        raise TriggerConflict(f"trigger source is not a file: {src}")
    if os.path.islink(dest):
        raise TriggerConflict(f"refusing to overwrite symlink: {dest}")
    if os.path.exists(dest) and not os.path.isfile(dest):
        raise TriggerConflict(f"not a regular file: {dest}")
    if dry_run:
        return "would materialize"
    parent = os.path.dirname(dest)
    try:
        os.makedirs(parent, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".mds-metrics.", dir=parent)
        os.close(fd)
        try:
            shutil.copy2(src, temporary)
            os.chmod(temporary, os.stat(src).st_mode & 0o777)
            os.replace(temporary, dest)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    except OSError as exc:
        raise TriggerConflict(f"cannot materialize {dest}: {exc}") from exc
    return "materialized"


def _safe_tree_files(src, dest):
    """Compare a managed source tree with an existing destination tree."""
    source_files = walk_files(src)
    if not source_files:
        raise TriggerConflict(f"trigger source tree is empty: {src}")
    if os.path.islink(dest):
        raise TriggerConflict(f"refusing to write through symlink: {dest}")
    if os.path.exists(dest) and not os.path.isdir(dest):
        raise TriggerConflict(f"not a directory: {dest}")
    existing = walk_files(dest)
    unmanaged = sorted(set(existing) - set(source_files))
    if unmanaged:
        raise TriggerConflict(
            f"unmanaged files in {dest}: {', '.join(unmanaged)}")
    for root, dirs, _files in os.walk(dest):
        for name in dirs:
            if os.path.islink(os.path.join(root, name)):
                raise TriggerConflict(
                    f"symlinked directory in {dest}: "
                    f"{os.path.join(root, name)}")
    return source_files


def _materialize_tree(src, dest, base, dry_run):
    source_files = _safe_tree_files(src, dest)
    status = "would materialize"
    for rel in sorted(source_files):
        status = _safe_copy_file(
            source_files[rel], os.path.join(dest, rel), base, dry_run)
    return status


def _claude_settings_path():
    return os.path.join(os.path.expanduser("~/.claude"), "settings.json")


def _claude_tool_path(workspace):
    return os.path.join(os.path.abspath(workspace), ".mds-harness",
                        ".agents", "tools", "metrics", "mds_metrics.py")


def _claude_hook_command(workspace):
    return (f"python3 {shlex.quote(_claude_tool_path(workspace))} "
            f"flush --source claude-code --auto 2>/dev/null || true")


def _legacy_claude_hook_command(workspace):
    return (f"python3 '{_claude_tool_path(workspace)}' "
            f"flush --source claude-code --auto 2>/dev/null || true")


@contextmanager
def _claude_settings_lock(settings_path):
    """Serialize read-modify-write access to one Claude settings file."""
    lock_path = settings_path + ".lock"
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, "a+") as lock_file:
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


def _load_claude_settings(settings_path):
    """Return ``(settings, error)`` for a safely shaped Claude settings file."""
    if not os.path.isfile(settings_path):
        return {"hooks": {"Stop": []}}, None
    try:
        with open(settings_path, encoding="utf-8") as fh:
            settings = json.load(fh)
    except (json.JSONDecodeError, OSError, UnicodeError) as exc:
        return None, f"{settings_path} is not valid JSON: {exc}"
    if not isinstance(settings, dict):
        return None, f"{settings_path} top level must be an object"
    hooks = settings.get("hooks", {})
    if hooks is None:
        hooks = {}
    if not isinstance(hooks, dict):
        return None, f"{settings_path} hooks must be an object"
    stop = hooks.get("Stop", [])
    if stop is None:
        stop = []
    if not isinstance(stop, list):
        return None, f"{settings_path} hooks.Stop must be a list"
    for entry in stop:
        if not isinstance(entry, dict):
            return None, f"{settings_path} hooks.Stop entries must be objects"
        entry_hooks = entry.get("hooks", [])
        if entry_hooks is None:
            entry_hooks = []
        if not isinstance(entry_hooks, list):
            return None, \
                f"{settings_path} Stop entry hooks must be a list"
        entry["hooks"] = entry_hooks
        for hook in entry_hooks:
            if not isinstance(hook, dict) or \
                    not isinstance(hook.get("command", ""), str):
                return None, \
                    f"{settings_path} Stop hooks must be objects with commands"
    settings["hooks"] = hooks
    hooks["Stop"] = stop
    return settings, None


def _write_claude_settings(settings_path, settings):
    parent = os.path.dirname(settings_path)
    os.makedirs(parent, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".settings.", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        try:
            mode = os.stat(settings_path).st_mode & 0o777
        except OSError:
            mode = 0o644
        os.chmod(temporary, mode)
        os.replace(temporary, settings_path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _ensure_claude_stop_hook(workspace, dry_run):
    """Add this workspace's exact mds-metrics Stop hook to Claude settings."""
    claude_dir = os.path.expanduser("~/.claude")
    if not os.path.isdir(claude_dir):
        return "skipped (~/.claude not found)"
    settings_path = _claude_settings_path()
    if os.path.islink(settings_path):
        return (f"conflict: refusing to replace symlinked settings file: "
                f"{settings_path}")
    command = _claude_hook_command(workspace)
    legacy_command = _legacy_claude_hook_command(workspace)

    def plan(settings):
        remaining = []
        removed_legacy = False
        for entry in settings["hooks"]["Stop"]:
            hooks = entry.get("hooks", [])
            kept = [hook for hook in hooks
                    if hook.get("command") != legacy_command]
            if len(kept) != len(hooks):
                removed_legacy = True
            if kept:
                replacement = dict(entry)
                replacement["hooks"] = kept
                remaining.append(replacement)
        exact = any(
            hook.get("command") == command
            for entry in remaining
            for hook in entry.get("hooks", []))
        return exact, removed_legacy, remaining

    if dry_run:
        settings, error = _load_claude_settings(settings_path)
        if error:
            return f"conflict: {error}; left in place"
        exact, removed_legacy, _ = plan(settings)
        if exact and not removed_legacy:
            return "already wired"
        if exact:
            return (f"would remove duplicate legacy Stop hook from "
                    f"{settings_path}")
        if removed_legacy:
            return f"would update legacy Stop hook in {settings_path}"
        return f"would add Stop hook to {settings_path}"

    with _claude_settings_lock(settings_path):
        settings, error = _load_claude_settings(settings_path)
        if error:
            return f"conflict: {error}; left in place"
        exact, removed_legacy, remaining = plan(settings)
        if not exact:
            remaining.append({
                "matcher": "",
                "hooks": [{"type": "command", "command": command,
                           "timeout": 30}],
            })
        if exact and not removed_legacy:
            return "already wired"
        settings["hooks"]["Stop"] = remaining
        try:
            _write_claude_settings(settings_path, settings)
        except OSError as exc:
            return (f"conflict: cannot write {settings_path}: {exc}; "
                    f"left in place")
        if exact:
            return (f"removed duplicate legacy Stop hook from "
                    f"{settings_path}")
        if removed_legacy:
            return f"updated legacy Stop hook in {settings_path}"
        return f"added Stop hook to {settings_path}"


def _remove_claude_stop_hook(workspace, dry_run):
    """Remove only this workspace's exact mds-metrics Stop hook."""
    claude_dir = os.path.expanduser("~/.claude")
    if not os.path.isdir(claude_dir):
        return "not installed (~/.claude not found)"
    settings_path = _claude_settings_path()
    if os.path.islink(settings_path):
        return (f"conflict: refusing to modify symlinked settings file: "
                f"{settings_path}")
    commands = {
        _claude_hook_command(workspace),
        _legacy_claude_hook_command(workspace),
    }

    def remaining_entries(settings):
        remaining = []
        removed = False
        for entry in settings["hooks"]["Stop"]:
            hooks = entry.get("hooks", [])
            kept = [hook for hook in hooks
                    if hook.get("command") not in commands]
            if len(kept) != len(hooks):
                removed = True
                if kept:
                    replacement = dict(entry)
                    replacement["hooks"] = kept
                    remaining.append(replacement)
            else:
                remaining.append(entry)
        return removed, remaining

    if dry_run:
        settings, error = _load_claude_settings(settings_path)
        if error:
            return f"conflict: {error}; left in place"
        removed, _ = remaining_entries(settings)
        return (f"would remove Stop hook from {settings_path}"
                if removed else "not installed")

    with _claude_settings_lock(settings_path):
        settings, error = _load_claude_settings(settings_path)
        if error:
            return f"conflict: {error}; left in place"
        removed, remaining = remaining_entries(settings)
        if not removed:
            return "not installed"
        settings["hooks"]["Stop"] = remaining
        try:
            _write_claude_settings(settings_path, settings)
        except OSError as exc:
            return (f"conflict: cannot write {settings_path}: {exc}; "
                    f"left in place")
        return f"removed Stop hook from {settings_path}"


def _omp_extension_source(harness):
    return os.path.join(harness, "triggers", "omp", "mds-metrics.ts")


def _omp_extension_dest():
    return os.path.join(os.path.expanduser("~/.omp"), "agent", "extensions",
                        "mds-metrics.ts")


def _materialize_omp(harness, dry_run):
    dest = _omp_extension_dest()
    base = os.path.expanduser("~")
    return _safe_copy_file(_omp_extension_source(harness), dest, base,
                           dry_run)


def _remove_omp(harness, dry_run):
    dest = _omp_extension_dest()
    src = _omp_extension_source(harness)
    if not os.path.exists(dest) and not os.path.islink(dest):
        return "not installed"
    _assert_no_symlink_path(dest, os.path.expanduser("~"))
    if not os.path.isfile(src):
        return f"conflict: cannot verify {dest} without {src}; left in place"
    if os.path.islink(dest):
        return f"conflict: refusing to remove symlink: {dest}"
    try:
        with open(src, "rb") as fh:
            source_bytes = fh.read()
        with open(dest, "rb") as fh:
            dest_bytes = fh.read()
    except OSError as exc:
        return f"conflict: cannot read {dest}: {exc}; left in place"
    if source_bytes != dest_bytes:
        return f"conflict: {dest} differs from harness source; left in place"
    if dry_run:
        return f"would remove {dest}"
    os.unlink(dest)
    return f"removed {dest}"


def _opencode_trigger_dest(workspace):
    return os.path.join(workspace, ".opencode", "plugins",
                        TRIGGER_PLUGIN_DIR)


def _opencode_trigger_source(harness):
    return os.path.join(harness, "triggers", "opencode")


def _materialize_opencode(harness, workspace, dry_run):
    src = _opencode_trigger_source(harness)
    dest = _opencode_trigger_dest(workspace)
    return _materialize_tree(src, dest, workspace, dry_run)


def _remove_opencode(harness, workspace, dry_run):
    src = _opencode_trigger_source(harness)
    dest = _opencode_trigger_dest(workspace)
    if not os.path.exists(dest) and not os.path.islink(dest):
        return "not installed"
    _assert_no_symlink_path(dest, workspace)
    if not os.path.isdir(src):
        return f"conflict: cannot verify {dest} without {src}; left in place"
    source_files = _safe_tree_files(src, dest)
    existing = walk_files(dest)
    if not dry_run:
        for rel, source_path in sorted(source_files.items()):
            dest_path = existing.get(rel)
            if not dest_path:
                continue
            try:
                with open(source_path, "rb") as fh:
                    source_bytes = fh.read()
                with open(dest_path, "rb") as fh:
                    dest_bytes = fh.read()
            except OSError as exc:
                raise TriggerConflict(
                    f"cannot read {dest_path}: {exc}") from exc
            if source_bytes != dest_bytes:
                raise TriggerConflict(
                    f"{dest_path} differs from harness source")
        for rel in sorted(existing):
            os.unlink(existing[rel])
        root = Path(dest)
        for directory in sorted((p for p in root.rglob("*")
                                 if p.is_dir()), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass
        try:
            root.rmdir()
        except OSError:
            pass
    return "would remove" if dry_run else "removed"


def materialize_triggers(harness, workspace, tools, dry_run):
    """Materialize selected triggers and safely remove deselected ones."""
    triggers_src = os.path.join(harness, "triggers")
    if not os.path.isdir(triggers_src):
        return {"skipped": "no triggers/ in harness"}
    report = {}
    operations = []
    for tool in TRIGGER_TOOLS:
        selected = tool in tools
        operations.append((tool, selected))
    for tool, selected in operations:
        try:
            if tool == "opencode":
                if selected:
                    status = _materialize_opencode(harness, workspace,
                                                  dry_run)
                    report[tool] = f"{status} {_opencode_trigger_dest(workspace)}"
                else:
                    status = _remove_opencode(harness, workspace, dry_run)
                    report[tool] = status
            elif tool == "omp":
                if selected:
                    status = _materialize_omp(harness, dry_run)
                    report[tool] = f"{status} {_omp_extension_dest()}"
                else:
                    report[tool] = _remove_omp(harness, dry_run)
            elif selected:
                report[tool] = _ensure_claude_stop_hook(workspace, dry_run)
            else:
                report[tool] = _remove_claude_stop_hook(workspace, dry_run)
        except TriggerConflict as exc:
            report[tool] = f"conflict: {exc}"
    return report


def _trigger_file_issue(dest, source_tree, name):
    if os.path.islink(dest):
        return f"Symlinked {name} trigger: {dest}"
    if not os.path.isfile(dest):
        return f"Missing {name} trigger: {dest}"
    if not os.path.isdir(source_tree):
        return f"Missing {name} trigger source: {source_tree}"
    try:
        with open(dest, "rb") as fh:
            installed = fh.read()
        with open(os.path.join(source_tree, os.path.basename(dest)), "rb") as fh:
            expected = fh.read()
    except OSError as exc:
        return f"Cannot read {name} trigger {dest}: {exc}"
    if installed != expected:
        return f"{name} trigger differs from harness source: {dest}"
    return None


def verify_triggers(workspace, tools, harness=None):
    """Trigger-side checks for --verify (issues list entries)."""
    issues = []
    if "opencode" in tools:
        source = _opencode_trigger_source(harness) if harness else ""
        dest = os.path.join(_opencode_trigger_dest(workspace), "index.ts")
        try:
            _assert_no_symlink_path(dest, workspace)
        except TriggerConflict as exc:
            issues.append(f"opencode trigger path is unsafe: {exc}")
        else:
            issue = _trigger_file_issue(dest, source, "opencode")
            if issue:
                issues.append(issue)
    if "omp" in tools:
        dest = _omp_extension_dest()
        source = _omp_extension_source(harness) if harness else ""
        unsafe_path = False
        try:
            _assert_no_symlink_path(dest, os.path.expanduser("~"))
        except TriggerConflict as exc:
            issues.append(f"omp trigger path is unsafe: {exc}")
            unsafe_path = True
        if not unsafe_path:
            if os.path.islink(dest):
                issues.append(f"Symlinked trigger: {dest}")
            elif not os.path.isfile(dest):
                issues.append(f"Missing omp trigger: {dest}")
            elif not os.path.isfile(source):
                issues.append(f"Missing omp trigger source: {source}")
            else:
                try:
                    with open(dest, "rb") as fh:
                        installed = fh.read()
                    with open(source, "rb") as fh:
                        expected = fh.read()
                except OSError as exc:
                    issues.append(f"Cannot read omp trigger {dest}: {exc}")
                else:
                    if installed != expected:
                        issues.append(
                            f"omp trigger differs from harness source: {dest}")
    if "claude-code" in tools:
        settings_path = _claude_settings_path()
        if os.path.islink(settings_path):
            issues.append(
                f"claude-code settings file is a symlink: {settings_path}")
        else:
            settings, error = _load_claude_settings(settings_path)
            if error:
                if os.path.isdir(os.path.expanduser("~/.claude")):
                    issues.append(error)
            else:
                command = _claude_hook_command(workspace)
                wired = any(
                    hook.get("command") == command
                    for entry in settings["hooks"]["Stop"]
                    for hook in entry.get("hooks", []))
                if not wired and \
                        os.path.isdir(os.path.expanduser("~/.claude")):
                    issues.append(
                        f"claude-code Stop hook not wired in {settings_path}")
    return issues


def verify(effective, workspace, tools, names, harness=None):
    """Re-check materialization + links without changing anything.

    Returns a list of issue strings (empty == OK).
    """
    issues = []
    agents_dir = os.path.join(workspace, ".agents")
    if os.path.islink(agents_dir):
        issues.append(f".agents is a symlink to {os.readlink(agents_dir)}; "
                      f"expected a real directory")
    elif not os.path.isdir(agents_dir):
        issues.append("Missing directory: .agents")
    else:
        for rel, src in sorted(effective.items()):
            dest = os.path.join(agents_dir, rel)
            unsafe_path = False
            try:
                _assert_no_symlink_path(dest, agents_dir)
            except TriggerConflict as exc:
                issues.append(f"Effective file path is unsafe: "
                              f".agents/{rel}: {exc}")
                unsafe_path = True
            if unsafe_path:
                continue
            if not os.path.exists(dest):
                issues.append(f"Missing effective file: .agents/{rel}")
            elif read_bytes(dest) != read_bytes(src):
                issues.append(f"Effective file differs from source: "
                              f".agents/{rel}")
    if ROOT_FILE in effective:
        c = link_check(os.path.join(workspace, "AGENTS.md"),
                       ".agents/AGENTS.md")
        if c:
            issues.append(c)
    for dest, target in expected_ade_links(tools, workspace, names):
        c = link_check(dest, target)
        if c:
            issues.append(c)
    issues += verify_triggers(workspace, tools, harness)
    return issues


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Materialize + verify the effective customization set.")
    parser.add_argument("--harness", required=True)
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--tools", default="",
                        help="comma-separated ADE selection")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dry-run", action="store_true",
                        help="report without changing anything")
    parser.add_argument("--verify", action="store_true",
                        help="check materialization + links; change nothing")
    args = parser.parse_args()

    harness, workspace = args.harness, args.workspace
    harness_agents = os.path.join(harness, ".agents")
    customizations = os.path.join(harness, "customizations")
    if not os.path.isdir(harness_agents):
        die(f"harness .agents not found: {harness_agents}")

    tools = [t.strip() for t in args.tools.split(",") if t.strip()]
    effective, overridden, added = compute_effective(harness_agents,
                                                     customizations)
    names = command_names(effective)
    agents_dir = os.path.join(workspace, ".agents")

    if args.verify:
        issues = verify(effective, workspace, tools, names, harness)
        report = {"command": "verify", "issues": issues,
                  "ok": not issues}
        _emit(report, args.json, _render_verify)
        return 0 if not issues else 1

    # materialize mode
    if os.path.islink(agents_dir):
        die(f".agents is a symlink to {os.readlink(agents_dir)}; the copy "
            f"model requires a real directory. Remove the symlink and rerun.",
            code=2)
    if not args.dry_run:
        os.makedirs(agents_dir, exist_ok=True)

    copied, conflicts = materialize(effective, agents_dir, args.dry_run)

    # root AGENTS.md -> the effective .agents/AGENTS.md (only if present)
    if ROOT_FILE in effective:
        root_status = ensure_link(os.path.join(workspace, "AGENTS.md"),
                                  ".agents/AGENTS.md", args.dry_run)
    else:
        root_status = "skipped (no AGENTS.md in effective set)"

    ade = {}
    for dest, target in expected_ade_links(tools, workspace, names):
        ade[os.path.relpath(dest, workspace)] = ensure_link(
            dest, target, args.dry_run)

    triggers = materialize_triggers(harness, workspace, tools, args.dry_run)
    trigger_conflicts = [
        f"{name}: {status}" for name, status in sorted(triggers.items())
        if isinstance(status, str) and status.startswith("conflict:")
    ]

    report = {
        "command": "customize",
        "effective_files": len(effective),
        "copied": 0 if args.dry_run else copied,
        "overridden_by_customization": overridden,
        "added_by_customization": added,
        "conflicts_left_in_place": conflicts + trigger_conflicts,
        "root_AGENTS_md": root_status,
        "ade_wiring": ade,
        "triggers": triggers,
        "dry_run": args.dry_run,
    }
    _emit(report, args.json, _render)
    return 2 if conflicts or trigger_conflicts else 0


def _emit(report, as_json, renderer):
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        renderer(report)


def _render(r):
    lines = ["# mds-customize", "",
             f"- Effective files: {r['effective_files']}",
             f"- Copied: {r['copied']}"
             + (" (dry run)" if r["dry_run"] else ""),
             f"- Root AGENTS.md: {r['root_AGENTS_md']}",
             "- Overridden by customization: "
             f"{len(r['overridden_by_customization'])}"]
    lines += [f"  - `{x}`" for x in r["overridden_by_customization"]]
    lines.append("- Added by customization: "
                 f"{len(r['added_by_customization'])}")
    lines += [f"  - `{x}`" for x in r["added_by_customization"]]
    if r["conflicts_left_in_place"]:
        lines.append("- Conflicts left in place: " +
                     ", ".join(f"`{c}`" for c in r["conflicts_left_in_place"]))
    if r["ade_wiring"]:
        lines += ["", "## ADE wiring", ""]
        lines += [f"- `{d}`: {s}"
                  for d, s in sorted(r["ade_wiring"].items())]
    if r.get("triggers"):
        lines += ["", "## Triggers (metrics capture)", ""]
        lines += [f"- `{k}`: {v}"
                  for k, v in sorted(r["triggers"].items())]
    print("\n".join(lines))


def _render_verify(r):
    if r["ok"]:
        print("Effective set and selected ADE links OK")
        return
    lines = [f"mds-verify: {len(r['issues'])} problem(s):"]
    lines += [f"  - {i}" for i in r["issues"]]
    print("\n".join(lines), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
