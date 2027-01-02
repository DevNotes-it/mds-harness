#!/usr/bin/env python3
"""mds-changelog: generate a changelog from Conventional Commits.

Deterministic tool (no agent judgment): reads a repo's git history, groups
commits by type, and emits a changelog. Markdown by default, JSON with --json.

The type -> section mapping lives in GROUPS below. "Breaking changes" are
detected separately (a `!` after the type or a BREAKING CHANGE footer) and
pinned to their own section. Anything unmapped lands in "Other" so nothing is
lost. Adjust GROUPS to rename or regroup; nothing else needs to change.

Usage:
  python3 mds_changelog.py [repo] [--from REF] [--to REF] [--limit N]
                           [--json] [--output FILE]
"""

import argparse
import json
import re
import subprocess
import sys
from collections import OrderedDict

# Conventional commit subject: type(scope)!: subject
COMMIT_RE = re.compile(
    r"^(?P<type>[a-zA-Z]+)"
    r"(?:\((?P<scope>[^()]*)\))?"
    r"(?P<breaking>!)?"
    r":\s*(?P<subject>.+)$"
)
BREAKING_FOOTER_RE = re.compile(r"^BREAKING[ -]CHANGE:[ \t]*(.*)$")
FOOTER_TOKEN_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9-]*(?::[ \t]|[ \t]+#)"
)
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")

BREAKING = "Breaking Changes"
OTHER = "Other"

# Section order -> commit types. Edit here to rename or regroup.
GROUPS = OrderedDict([
    ("Features", ["feat"]),
    ("Bug Fixes", ["fix"]),
    ("Maintenance", ["build", "ci", "chore", "perf"]),
    ("Documentation", ["docs"]),
])


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", repo, *args],
        capture_output=True, text=True, check=True,
    ).stdout


def _mask_fenced_code(body):
    masked = []
    fence = None
    for line in (body or "").splitlines():
        match = FENCE_RE.match(line)
        if fence is None:
            if match:
                marker = match.group(1)
                fence = (marker[0], len(marker))
                masked.append("")
                continue
            masked.append(line)
            continue
        if match:
            marker = match.group(1)
            if (
                marker[0] == fence[0]
                and len(marker) >= fence[1]
                and not match.group(2).strip()
            ):
                fence = None
        masked.append("")
    return masked


def _breaking_footers(body):
    lines = _mask_fenced_code(body)
    footers = []
    index = 0
    while index < len(lines):
        match = BREAKING_FOOTER_RE.match(lines[index])
        if match is None:
            index += 1
            continue
        description = [match.group(1).strip()]
        index += 1
        while index < len(lines):
            line = lines[index]
            if BREAKING_FOOTER_RE.match(line) or FOOTER_TOKEN_RE.match(line):
                break
            description.append(line)
            index += 1
        footers.append("\n".join(description).strip())
    return footers


def parse_commit(subject, body):
    subject = subject.strip()
    footers = _breaking_footers(body)
    breaking = bool(footers)
    footer = "\n\n".join(footers).strip()
    match = COMMIT_RE.match(subject)
    if match:
        commit = {
            "type": match.group("type").lower(),
            "scope": match.group("scope") or "",
            "subject": match.group("subject").strip(),
            "breaking": breaking or bool(match.group("breaking")),
            "conventional": True,
        }
    else:
        commit = {
            "type": "", "scope": "", "subject": subject,
            "breaking": breaking, "conventional": False,
        }
    if footer:
        commit["breaking_change"] = footer
    return commit


def section_for(commit):
    if commit["breaking"]:
        return BREAKING
    for section, types in GROUPS.items():
        if commit["type"] in types:
            return section
    return OTHER


def collect(repo, ref_from=None, ref_to=None, limit=None):
    rev = None
    if ref_from:
        rev = f"{ref_from}..{ref_to}" if ref_to else f"{ref_from}.."
    elif ref_to:
        rev = ref_to
    # Unit/record separators keep multi-line bodies intact.
    fmt = "%H%x1f%h%x1f%s%x1f%b%x1e"
    args = ["log", f"--format={fmt}"]
    if rev:
        args.append(rev)
    if limit:
        args.append(f"-n{int(limit)}")
    commits = []
    for record in git(repo, *args).split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 4:
            continue
        full, short, subject, body = parts[0], parts[1], parts[2], parts[3]
        commit = parse_commit(subject, body)
        commit["hash"] = short
        commits.append(commit)
    return commits


def group(commits):
    sections = OrderedDict([(BREAKING, [])] + [(name, []) for name in GROUPS] + [(OTHER, [])])
    for commit in commits:
        sections[section_for(commit)].append(commit)
    return OrderedDict((name, items) for name, items in sections.items() if items)


def render_markdown(grouped):
    lines = ["# Changelog", ""]
    for section, commits in grouped.items():
        lines.append(f"## {section}")
        lines.append("")
        for c in commits:
            scope = f"**{c['scope']}:** " if c["scope"] else ""
            entry = f"- {scope}{c['subject']} (`{c['hash']}`)"
            if c.get("breaking_change"):
                footer = c["breaking_change"].replace("\n", "\n  ")
                entry += f" — {footer}"
            lines.append(entry)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(
        description="Generate a changelog from Conventional Commits.")
    parser.add_argument("repo", nargs="?", default=".",
                        help="git repository to read (default: current directory)")
    parser.add_argument("--from", dest="ref_from",
                        help="start ref, exclusive (e.g. a release tag)")
    parser.add_argument("--to", dest="ref_to", help="end ref, inclusive")
    parser.add_argument("--limit", type=int, help="maximum number of commits")
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of Markdown")
    parser.add_argument("--output", help="write to this file instead of stdout")
    args = parser.parse_args()

    try:
        commits = collect(args.repo, args.ref_from, args.ref_to, args.limit)
    except subprocess.CalledProcessError as exc:
        print(f"git failed: {exc.stderr.strip()}", file=sys.stderr)
        return 1

    if not commits:
        print("No commits found.", file=sys.stderr)
        return 1

    grouped = group(commits)
    if args.json:
        output = json.dumps(grouped, indent=2, ensure_ascii=False)
    else:
        output = render_markdown(grouped)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(output if output.endswith("\n") else output + "\n")
        print(f"Wrote {args.output}", file=sys.stderr)
    else:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())