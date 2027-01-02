#!/usr/bin/env python3
"""Plan a semantic-version GitHub release from Conventional Commits."""

import argparse
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG_PATH = ROOT / ".agents/tools/changelog/mds_changelog.py"
TAG_RE = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


class PlanError(RuntimeError):
    pass


def load_changelog():
    spec = importlib.util.spec_from_file_location("mds_changelog", CHANGELOG_PATH)
    if spec is None or spec.loader is None:
        raise PlanError(f"cannot load {CHANGELOG_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


changelog = load_changelog()


def git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True
    )
    if result.returncode:
        raise PlanError(result.stderr.strip() or "git command failed")
    return result.stdout


def latest_tag(repo):
    output = git(repo, "tag", "--list", "--merged", "HEAD", "--sort=-v:refname")
    return next((tag for tag in output.splitlines() if TAG_RE.fullmatch(tag)), None)


def version_key(tag):
    match = TAG_RE.fullmatch(tag)
    return tuple(int(part) for part in match.groups()) if match else None


def all_release_tags(repo):
    output = git(repo, "tag", "--list")
    return [tag for tag in output.splitlines() if TAG_RE.fullmatch(tag)]


def validate_version_is_new(repo, tag):
    existing = all_release_tags(repo)
    if tag in existing:
        raise PlanError(f"release tag already exists: {tag}")
    requested = version_key(tag)
    conflicts = [item for item in existing if version_key(item) > requested]
    if conflicts:
        names = ", ".join(sorted(conflicts, key=version_key))
        raise PlanError(
            f"computed release tag {tag} is lower than existing tag(s): {names}"
        )


def commits_since(repo, tag):
    fmt = "%H%x1f%h%x1f%s%x1f%b%x1e"
    rev = f"{tag}..HEAD" if tag else "HEAD"
    output = git(repo, "log", "--no-merges", f"--format={fmt}", rev)
    commits = []
    for record in output.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 4:
            continue
        commit = changelog.parse_commit(parts[2], parts[3])
        commit["hash"] = parts[1]
        commits.append(commit)
    return commits


def bump_for(commits):
    conventional = [commit for commit in commits if commit["conventional"]]
    if any(commit["breaking"] for commit in conventional):
        return "major"
    types = {commit["type"] for commit in conventional}
    if "feat" in types:
        return "minor"
    if "fix" in types:
        return "patch"
    return None


def group_for_release(commits):
    normalized = [
        {**commit, "breaking": False} if not commit["conventional"] else commit
        for commit in commits
    ]
    return changelog.group(normalized)


def next_version(tag, bump):
    if tag is None:
        major = minor = patch = 0
    else:
        match = TAG_RE.fullmatch(tag)
        if match is None:
            raise PlanError(f"invalid release tag: {tag}")
        major, minor, patch = (int(part) for part in match.groups())
    if bump == "major":
        return f"v{major + 1}.0.0"
    if bump == "minor":
        return f"v{major}.{minor + 1}.0"
    if bump == "patch":
        return f"v{major}.{minor}.{patch + 1}"
    raise PlanError(f"unknown version bump: {bump}")


def plan_release(repo):
    last_tag = latest_tag(repo)
    commits = commits_since(repo, last_tag)
    bump = bump_for(commits)
    if bump is None:
        return None
    tag = next_version(last_tag, bump)
    validate_version_is_new(repo, tag)
    notes = changelog.render_markdown(group_for_release(commits))
    notes = notes.replace("# Changelog\n", f"# {tag}\n", 1)
    return {"tag": tag, "bump": bump, "notes": notes, "commits": len(commits)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--tag-file", required=True)
    parser.add_argument("--notes-file", required=True)
    args = parser.parse_args()
    try:
        plan = plan_release(Path(args.repo).resolve())
        tag_path = Path(args.tag_file)
        notes_path = Path(args.notes_file)
        tag_path.write_text(plan["tag"] if plan else "", encoding="utf-8")
        notes_path.write_text(plan["notes"] if plan else "", encoding="utf-8")
    except (OSError, PlanError) as exc:
        print(f"release plan failed: {exc}", file=sys.stderr)
        return 1
    if plan is None:
        print("No release planned: no feat, fix, or breaking change since the latest tag.")
    else:
        print(f"Planned {plan['tag']} ({plan['bump']}; {plan['commits']} commits).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
