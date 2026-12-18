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
import sys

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
    for r, _dirs, files in os.walk(sub_path):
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


def _replace_tree(src, dest, dry_run):
    """Replace a harness-owned directory tree (the dest name is
    harness-specific: `.opencode/plugins/mds-metrics/`)."""
    if dry_run:
        return
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(src, dest)


def _ensure_claude_stop_hook(workspace, dry_run):
    """Add the mds-metrics Stop hook to ~/.claude/settings.json. Idempotent;
    never touches other entries; corrupt JSON is a reported conflict. The
    hook is self-scoping: `flush --auto` captures only sessions inside task
    worktrees, and stays silent while the tool is not on main yet."""
    claude_dir = os.path.expanduser("~/.claude")
    if not os.path.isdir(claude_dir):
        return "skipped (~/.claude not found)"
    settings_path = os.path.join(claude_dir, "settings.json")
    tool = os.path.join(workspace, ".mds-harness", ".agents", "tools",
                        "metrics", "mds_metrics.py")
    command = (f"python3 '{tool}' flush --source claude-code --auto "
               f"2>/dev/null || true")
    settings = {}
    if os.path.isfile(settings_path):
        try:
            with open(settings_path) as fh:
                settings = json.load(fh)
        except (json.JSONDecodeError, OSError):
            return (f"conflict: {settings_path} is not valid JSON; "
                    f"left in place")
    hooks = settings.setdefault("hooks", {})
    stop = hooks.setdefault("Stop", [])
    for entry in stop:
        for h in entry.get("hooks", []):
            if "mds_metrics.py" in h.get("command", ""):
                return "already wired"
    if dry_run:
        return f"would add Stop hook to {settings_path}"
    stop.append({"matcher": "",
                 "hooks": [{"type": "command", "command": command,
                            "timeout": 30}]})
    tmp = settings_path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(settings, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, settings_path)
    return f"added Stop hook to {settings_path}"


def materialize_triggers(harness, workspace, tools, dry_run):
    """Materialize the per-ADE metrics-capture triggers from `triggers/`
    into each ADE's read location. Trigger = thin invoker of the shared
    Python tool; all data logic lives in the tool."""
    triggers_src = os.path.join(harness, "triggers")
    if not os.path.isdir(triggers_src):
        return {"skipped": "no triggers/ in harness"}
    report = {}
    if "opencode" in tools:
        src = os.path.join(triggers_src, "opencode")
        dest = os.path.join(workspace, ".opencode", "plugins",
                            TRIGGER_PLUGIN_DIR)
        if os.path.isdir(src):
            _replace_tree(src, dest, dry_run)
            report["opencode"] = (("would materialize " if dry_run
                                   else "materialized ") + dest)
        else:
            report["opencode"] = "skipped (no triggers/opencode)"
    if "omp" in tools:
        src = os.path.join(triggers_src, "omp", "mds-metrics.ts")
        dest = os.path.join(workspace, ".omp", "extensions",
                            "mds-metrics.ts")
        if os.path.isfile(src):
            if dry_run:
                report["omp"] = f"would materialize {dest}"
            else:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(src, dest)
                report["omp"] = f"materialized {dest}"
        else:
            report["omp"] = "skipped (no triggers/omp/mds-metrics.ts)"
    if "claude-code" in tools:
        report["claude-code"] = _ensure_claude_stop_hook(workspace, dry_run)
    return report


def verify_triggers(workspace, tools):
    """Trigger-side checks for --verify (issues list entries)."""
    issues = []
    if "opencode" in tools:
        dest = os.path.join(workspace, ".opencode", "plugins",
                            TRIGGER_PLUGIN_DIR, "index.ts")
        if not os.path.isfile(dest):
            issues.append(f"Missing opencode trigger: {dest}")
    if "omp" in tools:
        dest = os.path.join(workspace, ".omp", "extensions",
                            "mds-metrics.ts")
        if not os.path.isfile(dest):
            issues.append(f"Missing omp trigger: {dest}")
    if "claude-code" in tools:
        settings_path = os.path.expanduser("~/.claude/settings.json")
        wired = False
        if os.path.isfile(settings_path):
            try:
                with open(settings_path) as fh:
                    settings = json.load(fh)
                for entry in settings.get("hooks", {}).get("Stop", []):
                    for h in entry.get("hooks", []):
                        if "mds_metrics.py" in h.get("command", ""):
                            wired = True
            except (json.JSONDecodeError, OSError):
                pass
        if not wired and os.path.isdir(os.path.expanduser("~/.claude")):
            issues.append(f"claude-code Stop hook not wired in {settings_path}")
    return issues


def verify(effective, workspace, tools, names):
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
    issues += verify_triggers(workspace, tools)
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
        issues = verify(effective, workspace, tools, names)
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

    report = {
        "command": "customize",
        "effective_files": len(effective),
        "copied": 0 if args.dry_run else copied,
        "overridden_by_customization": overridden,
        "added_by_customization": added,
        "conflicts_left_in_place": conflicts,
        "root_AGENTS_md": root_status,
        "ade_wiring": ade,
        "triggers": triggers,
        "dry_run": args.dry_run,
    }
    _emit(report, args.json, _render)
    return 2 if conflicts else 0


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
