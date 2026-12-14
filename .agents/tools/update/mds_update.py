#!/usr/bin/env python3
"""mds-update: manifest-driven update of an installed MDS Harness.

Deterministic tool (no agent judgment). It validates the update manifest,
stages the target release, backs up managed paths, replaces them from the
release, bumps the version in config.yaml, and verifies the result. It emits a
structured report. The agent keeps the judgment: approval, conflict handling,
commit + PR/MR, and talking to the developer.

The update replaces ONLY managed_paths with the staged release. Everything
else — team data (config.yaml, sdlc/, customizations/, repos-data/) and the
runtime dirs (.versions/, .backup/) — is preserved. Managed and excluded paths
are disjoint, so there are no file-level conflicts.

Stdlib only; runs from a git checkout with no build step.

Usage:
  python3 mds_update.py plan      --version <v> [--harness PATH] [--json]
  python3 mds_update.py conflicts --version <v> [--harness PATH] [--json]
  python3 mds_update.py apply     --version <v> --backup <dir>
                                  [--harness PATH] [--json]
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime

MANIFEST_NAME = "update-manifest.yaml"
CONFIG_NAME = "config.yaml"
VERSIONS_DIR = ".versions"
CUSTOMIZATION_ROOT = "customizations"   # team data; mirrors .agents/ rel-paths
AGENTS_REL = ".agents"                  # customizations override harness defaults here
# Only these top-level paths mirror customizable harness content; anything else
# under customizations/ (descriptive READMEs, selfimprovements/ staging) is not
# a customization and is ignored by the conflict check.
CUSTOMIZABLE_TOPS = ("commands", "agents", "skills", "AGENTS.md")


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def die(message, code=1):
    print(f"mds-update: {message}", file=sys.stderr)
    sys.exit(code)


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def git(repo, *args, check=True):
    result = subprocess.run(
        ["git", "-C", repo, *args],
        capture_output=True, text=True,
    )
    if check and result.returncode != 0:
        die(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


# --------------------------------------------------------------------------
# manifest parsing (targeted, stdlib-only — structure is fixed and simple)
# --------------------------------------------------------------------------

def _strip_comment(s):
    """Drop a trailing inline comment (whitespace followed by '#')."""
    return re.split(r"\s+#", s, maxsplit=1)[0].strip()


def parse_manifest(text):
    """Return (managed_paths, excluded_paths) from manifest text.

    Targeted parser for the fixed manifest structure: two top-level keys, each
    a list of `- <path>` items. Inline comments are stripped.
    """
    managed, excluded = [], []
    current = None
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        stripped = _strip_comment(stripped)
        if not stripped:
            continue
        if stripped == "managed_paths:":
            current = managed
            continue
        if stripped == "excluded_paths:":
            current = excluded
            continue
        if stripped.startswith("- "):
            if current is None:
                die(f"manifest list item outside a list: {stripped!r}")
            current.append(stripped[2:].strip().strip('"').strip("'"))
            continue
        # any other top-level key resets the current list
        current = None
    return managed, excluded


def validate_paths(paths, source):
    """Relative paths, no '..', no absolute, no drive/UNC."""
    bad = []
    for p in paths:
        if not p:
            bad.append((p, "empty"))
        elif p.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", p):
            bad.append((p, "absolute"))
        elif ".." in p.replace("\\", "/").split("/"):
            bad.append((p, "parent reference"))
    if bad:
        for p, why in bad:
            print(f"mds-update: {source} path {p!r} invalid: {why}", file=sys.stderr)
        sys.exit(1)


def load_manifest(harness):
    path = os.path.join(harness, MANIFEST_NAME)
    if not os.path.isfile(path):
        die(f"manifest not found: {path}")
    managed, excluded = parse_manifest(read_text(path))
    if not managed:
        die("manifest has no managed_paths")
    validate_paths(managed, "managed")
    validate_paths(excluded, "excluded")
    overlap = set(managed) & set(excluded)
    if overlap:
        die(f"managed/excluded overlap: {sorted(overlap)}")
    return managed, excluded


# --------------------------------------------------------------------------
# config parsing + targeted edit (comments and other keys are preserved)
# --------------------------------------------------------------------------

_HARNESS_BLOCK_RE = re.compile(r"^harness:[ \t]*$", re.MULTILINE)


def find_harness_block(text):
    """Return (start_line, end_line) indices of the harness: block."""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if _HARNESS_BLOCK_RE.match(line):
            start = i
            break
    if start is None:
        return None, None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        # a new top-level key (no leading whitespace, not a comment/blank)
        if lines[j] and not lines[j][0].isspace() and not lines[j].lstrip().startswith("#"):
            end = j
            break
    return start, end


def read_harness_field(text, field):
    """Read a scalar field from the harness: block (e.g. version)."""
    start, end = find_harness_block(text)
    if start is None:
        return None
    pattern = re.compile(r"^[ \t]+" + re.escape(field) + r":[ \t]*(.*)$")
    for line in text.splitlines()[start:end]:
        m = pattern.match(line)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    return None


def set_harness_field(text, field, value):
    """Replace (or insert) a scalar field in the harness: block, preserving
    comments, order, and every other line."""
    lines = text.splitlines()
    start, end = find_harness_block(text)
    if start is None:
        die("config.yaml has no harness: block")
    pattern = re.compile(r"^[ \t]+" + re.escape(field) + r":[ \t]*")
    replaced = False
    for i in range(start + 1, end):
        if pattern.match(lines[i]):
            indent = len(lines[i]) - len(lines[i].lstrip())
            lines[i] = " " * indent + f"{field}: {value}"
            replaced = True
            break
    if not replaced:
        # insert right after the harness: line, matching existing indentation
        lines.insert(start + 1, f"  {field}: {value}")
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


# --------------------------------------------------------------------------
# staging
# --------------------------------------------------------------------------

def source_repository(harness):
    url = read_harness_field(read_text(os.path.join(harness, CONFIG_NAME)),
                             "source_repository")
    if not url:
        die("config.yaml harness.source_repository is empty")
    return url


def current_version(harness):
    v = read_harness_field(read_text(os.path.join(harness, CONFIG_NAME)), "version")
    return v or ""


def remote_has_tag(url, version):
    """Exact tag match; bounded by a timeout so a bad network never hangs."""
    try:
        result = subprocess.run(
            ["git", "ls-remote", "--tags", url],
            capture_output=True, text=True, timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    if result.returncode != 0:
        return False
    target = f"refs/tags/{version}"
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].strip() in (target, target + "^{}"):
            return True
    return False


def stage_release(harness, version, url):
    """Clone <version> into .versions/<version>. Returns the staging dir."""
    versions_dir = os.path.join(harness, VERSIONS_DIR)
    target = os.path.join(versions_dir, version)
    if os.path.exists(target):
        shutil.rmtree(target)
    os.makedirs(versions_dir, exist_ok=True)
    git(".", "clone", "--branch", version, "--depth", "1", url, target)
    return target


# --------------------------------------------------------------------------
# backup + replace + verify
# --------------------------------------------------------------------------

def existing_managed(harness, managed):
    return [p for p in managed
            if os.path.exists(os.path.join(harness, p.rstrip("/")))]


def backup_managed(harness, managed, backup_dir, stamp):
    dest_root = os.path.join(backup_dir, stamp)
    for p in existing_managed(harness, managed):
        src = os.path.join(harness, p.rstrip("/"))
        dest = os.path.join(dest_root, p.rstrip("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isdir(src):
            if os.path.exists(dest):
                shutil.rmtree(dest)
            shutil.copytree(src, dest)
        else:
            shutil.copy2(src, dest)
    return dest_root


def replace_managed(harness, release, managed):
    """Replace each managed path with the release's version (mirror dirs)."""
    replaced, added, missing = [], [], []
    for p in managed:
        rel = p.rstrip("/")
        src = os.path.join(release, rel)
        dest = os.path.join(harness, rel)
        if not os.path.exists(src):
            missing.append(p)
            continue
        if os.path.exists(dest):
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            else:
                os.remove(dest)
        os.makedirs(os.path.dirname(dest) or harness, exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, dest)
        else:
            shutil.copy2(src, dest)
        replaced.append(p)
    return replaced, missing


def verify_managed(harness, release, managed):
    """Managed paths must match the release after replacement."""
    mismatches = []
    for p in managed:
        rel = p.rstrip("/")
        src = os.path.join(release, rel)
        dest = os.path.join(harness, rel)
        if not os.path.exists(src):
            continue
        if os.path.isdir(src):
            if not _dir_same(src, dest):
                mismatches.append(p)
        else:
            if not os.path.isfile(dest) or \
                    read_bytes(src) != read_bytes(dest):
                mismatches.append(p)
    return mismatches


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


def _dir_same(a, b):
    """True if two directories hold identical file contents (recursively)."""
    if not os.path.isdir(b):
        return False

    def contents(root):
        out = {}
        for r, _dirs, files in os.walk(root):
            for f in files:
                p = os.path.join(r, f)
                out[os.path.relpath(p, root)] = read_bytes(p)
        return out

    return contents(a) == contents(b)


def remotes_snapshot(harness):
    return git(harness, "remote", "-v", check=False) or ""


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def cmd_plan(args):
    harness = args.harness
    managed, excluded = load_manifest(harness)
    config_path = os.path.join(harness, CONFIG_NAME)
    if not os.path.isfile(config_path):
        die(f"config not found: {config_path}")
    config_text = read_text(config_path)
    url = source_repository(harness)
    current = current_version(harness)
    target = args.version

    exists = remote_has_tag(url, target)
    report = {
        "command": "plan",
        "harness": os.path.abspath(harness),
        "source_repository": url,
        "current_version": current,
        "target_version": target,
        "target_exists_in_source": exists,
        "managed_paths": managed,
        "excluded_paths_preserved": excluded,
        "config_would_set": {
            "version": target,
            "previous_version": current,
            "updated": date.today().isoformat(),
        },
        "actions": [
            f"stage {target} into {VERSIONS_DIR}/{target}",
            "back up existing managed paths",
            "replace managed paths from the staged release",
            "bump harness.version / previous_version / updated in config.yaml",
            "verify managed match the release; excluded + remotes unchanged",
        ],
    }
    _emit(report, args.json)
    if not exists:
        print(f"mds-update: warning: tag {target!r} not found in source "
              f"repository", file=sys.stderr)
    return 0


def cmd_apply(args):
    harness = args.harness
    managed, excluded = load_manifest(harness)
    config_path = os.path.join(harness, CONFIG_NAME)
    if not os.path.isfile(config_path):
        die(f"config not found: {config_path}")
    url = source_repository(harness)
    current = current_version(harness)
    target = args.version
    backup_dir = args.backup

    if not remote_has_tag(url, target):
        die(f"tag {target!r} not found in source repository {url}")

    # snapshot remotes + excluded-path presence so we can prove they are untouched
    remotes_before = remotes_snapshot(harness)
    excluded_before = {p: os.path.exists(os.path.join(harness, p.rstrip("/")))
                       for p in excluded}

    # 1. stage
    release = stage_release(harness, target, url)

    # 2. back up existing managed paths
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_root = backup_managed(harness, managed, backup_dir, stamp)

    # 3. replace managed paths from the release
    replaced, missing = replace_managed(harness, release, managed)

    # 4. bump the version in config.yaml (targeted edit; comments preserved)
    config_text = read_text(config_path)
    config_text = set_harness_field(config_text, "version", target)
    config_text = set_harness_field(config_text, "previous_version", current)
    config_text = set_harness_field(config_text, "updated",
                                    date.today().isoformat())
    with open(config_path, "w", encoding="utf-8") as handle:
        handle.write(config_text)

    # 5. verify
    mismatches = verify_managed(harness, release, managed)
    excluded_after = {p: os.path.exists(os.path.join(harness, p.rstrip("/")))
                      for p in excluded}
    excluded_intact = all(excluded_before[p] == excluded_after[p] for p in excluded)
    remotes_intact = remotes_snapshot(harness) == remotes_before

    report = {
        "command": "apply",
        "harness": os.path.abspath(harness),
        "from_version": current,
        "to_version": target,
        "staged": os.path.relpath(release, harness),
        "backup": backup_root,
        "managed_replaced": replaced,
        "managed_missing_in_release": missing,
        "verify_managed_match_release": not mismatches,
        "verify_mismatches": mismatches,
        "verify_excluded_untouched": excluded_intact,
        "verify_remotes_unchanged": remotes_intact,
        "next": [
            "re-run the setup: reconcile install links (default-setup + verify)",
            "commit on a branch (chore(mds-harness): update to "
            f"{target}), open a PR/MR, merge, then fast-forward main",
        ],
    }
    _emit(report, args.json)
    if mismatches or not excluded_intact or not remotes_intact:
        print("mds-update: verification failed — inspect the report; the "
              "backup is intact for recovery", file=sys.stderr)
        return 2
    return 0


def cmd_conflicts(args):
    """Report customizations that overlap files the target release changed.

    Customizations live in excluded paths (preserved); defaults in managed
    paths (replaced). The layers are disjoint at the file level, so an update
    never corrupts a customization — but a customization can MASK a change the
    release made to the same file. This check stages the release, maps each
    customization to its managed path under .agents/, and classifies it so the
    agent can present keep / retire / rework to the developer.
    """
    harness = args.harness
    load_manifest(harness)  # validate the manifest even for a read-only check
    config_path = os.path.join(harness, CONFIG_NAME)
    if not os.path.isfile(config_path):
        die(f"config not found: {config_path}")
    url = source_repository(harness)
    current = current_version(harness)
    target = args.version

    # stage the release; reuse an existing staging if one is already present
    release = os.path.join(harness, VERSIONS_DIR, target)
    if os.path.isdir(os.path.join(release, ".git")):
        staged = release
    else:
        if not remote_has_tag(url, target):
            die(f"tag {target!r} not found in source repository {url}")
        staged = stage_release(harness, target, url)

    cus_files = walk_files(os.path.join(harness, CUSTOMIZATION_ROOT))
    items = []
    for rel, cus_path in sorted(cus_files.items()):
        if rel.split("/")[0] not in CUSTOMIZABLE_TOPS:
            continue  # descriptive / structural file, not a customization
        managed_rel = f"{AGENTS_REL}/{rel}"   # customizations mirror .agents/
        cur = os.path.join(harness, managed_rel)
        tgt = os.path.join(staged, managed_rel)
        cus_bytes = read_bytes(cus_path)
        has_cur, has_tgt = os.path.isfile(cur), os.path.isfile(tgt)

        if not has_cur and not has_tgt:
            kind = "new_file"
            note = ("customization adds a file the harness does not have; "
                    "no action")
        elif has_cur and not has_tgt:
            kind = "orphaned"
            note = ("the release removed this file; retire the customization "
                    "or keep it as an override of a removed file")
        elif not has_cur and has_tgt:
            kind = "added_by_release"
            note = ("the release added a file at this path; reconcile — your "
                    "customization may now be redundant")
        else:
            cur_bytes, tgt_bytes = read_bytes(cur), read_bytes(tgt)
            if cus_bytes == tgt_bytes:
                kind = "adopted"
                note = ("upstream now ships your change; retire the "
                        "customization")
            elif cur_bytes != tgt_bytes:
                kind = "masked"
                note = ("your customization overrides a file the release "
                        "changed; keep / retire / rework")
            else:
                kind = "unchanged"
                note = "the release did not change this file; no action needed"

        items.append({
            "customization": os.path.relpath(cus_path, harness),
            "managed_path": managed_rel,
            "kind": kind,
            "note": note,
        })

    counts = {}
    for it in items:
        counts[it["kind"]] = counts.get(it["kind"], 0) + 1

    report = {
        "command": "conflicts",
        "harness": os.path.abspath(harness),
        "current_version": current,
        "target_version": target,
        "staged": os.path.relpath(staged, harness),
        "customization_count": len(items),
        "by_kind": counts,
        "items": items,
        "guidance": {
            "keep": "keep the customization; it stays in effect over the new "
                    "default",
            "retire": "remove the customization (upstream adopted it or the "
                      "file is gone)",
            "rework": "reapply the customization's intent on top of the new "
                      "default",
        },
    }
    _emit(report, args.json)
    return 0


def _emit(report, as_json):
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _render_markdown(report)


def _render_markdown(report):
    lines = [f"# mds-update {report['command']}", ""]
    if report["command"] == "plan":
        lines += [
            f"- Source: `{report['source_repository']}`",
            f"- Version: `{report['current_version'] or '(none)'}` → "
            f"`{report['target_version']}` "
            f"(in source: {'yes' if report['target_exists_in_source'] else 'NO'})",
            "",
            "## Managed paths (replaced)", "",
        ]
        lines += [f"- `{p}`" for p in report["managed_paths"]]
        lines += ["", "## Preserved (excluded / team data)", ""]
        lines += [f"- `{p}`" for p in report["excluded_paths_preserved"]]
        cw = report["config_would_set"]
        lines += ["", "## config.yaml would set", "",
                  f"- `version`: `{cw['version']}`",
                  f"- `previous_version`: `{cw['previous_version']}`",
                  f"- `updated`: `{cw['updated']}`", "", "## Actions", ""]
        lines += [f"{i + 1}. {a}" for i, a in enumerate(report["actions"])]
    elif report["command"] == "conflicts":
        lines += [
            f"- Version: `{report['current_version'] or '(none)'}` → "
            f"`{report['target_version']}`",
            f"- Staged: `{report['staged']}`",
            f"- Customizations checked: {report['customization_count']}",
        ]
        if report["by_kind"]:
            lines += ["", "## By kind", ""]
            lines += [f"- {k}: {v}" for k, v in
                      sorted(report["by_kind"].items())]
        actionable = [it for it in report["items"]
                      if it["kind"] in ("masked", "orphaned",
                                        "added_by_release", "adopted")]
        if actionable:
            lines += ["", "## Needs a decision", ""]
            for it in actionable:
                lines.append(f"- `{it['customization']}` → "
                             f"`{it['managed_path']}` "
                             f"**{it['kind']}**: {it['note']}")
        if report["items"]:
            lines += ["", "## All customizations", ""]
            for it in report["items"]:
                lines.append(f"- `{it['customization']}`: {it['kind']}")
        lines += ["", "## Guidance", ""]
        for k, v in report["guidance"].items():
            lines.append(f"- **{k}**: {v}")
    else:
        lines += [
            f"- From `{report['from_version'] or '(none)'}` to "
            f"`{report['to_version']}`",
            f"- Staged: `{report['staged']}`",
            f"- Backup: `{report['backup']}`",
            f"- Managed replaced: {len(report['managed_replaced'])}",
            f"- Managed missing in release: "
            f"{len(report['managed_missing_in_release'])}",
            f"- Verify managed match release: "
            f"{'PASS' if report['verify_managed_match_release'] else 'FAIL'}",
            f"- Verify excluded untouched: "
            f"{'PASS' if report['verify_excluded_untouched'] else 'FAIL'}",
            f"- Verify remotes unchanged: "
            f"{'PASS' if report['verify_remotes_unchanged'] else 'FAIL'}",
            "", "## Next", "",
        ]
        lines += [f"{i + 1}. {n}" for i, n in enumerate(report["next"])]
    print("\n".join(lines))


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def detect_harness(explicit):
    if explicit:
        return explicit
    if os.path.isfile(os.path.join(".", MANIFEST_NAME)) and \
            os.path.isfile(os.path.join(".", CONFIG_NAME)):
        return "."
    if os.path.isfile(os.path.join(".mds-harness", MANIFEST_NAME)):
        return ".mds-harness"
    die("could not locate the harness root (no update-manifest.yaml here or "
        "in .mds-harness/); pass --harness <path>")


def main():
    parser = argparse.ArgumentParser(
        description="Manifest-driven update of an installed MDS Harness.")
    parser.add_argument("--harness",
                        help="harness root (default: auto-detect)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="validate + dry-run report")
    p_plan.add_argument("--version", required=True, help="target release tag")
    p_plan.add_argument("--json", action="store_true")

    p_apply = sub.add_parser("apply", help="stage + backup + replace + bump + verify")
    p_apply.add_argument("--version", required=True, help="target release tag")
    p_apply.add_argument("--backup", required=True,
                         help="backup directory for managed paths")
    p_apply.add_argument("--json", action="store_true")

    p_conf = sub.add_parser(
        "conflicts",
        help="report customizations overlapping files the release changed")
    p_conf.add_argument("--version", required=True, help="target release tag")
    p_conf.add_argument("--json", action="store_true")

    args = parser.parse_args()
    args.harness = detect_harness(args.harness)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "conflicts":
        return cmd_conflicts(args)
    return cmd_apply(args)


if __name__ == "__main__":
    sys.exit(main())
