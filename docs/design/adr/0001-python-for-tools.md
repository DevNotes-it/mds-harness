# 0001: Python for mds-harness tools

| Field      | Value                                       |
| ---------- | ------------------------------------------- |
| Status     | Accepted                                    |
| Date       | 2026-07-17                                  |
| Decided by | Dariusz Luber                               |
| Scope      | Language standard for all mds-harness tools |

## Context

mds-harness will grow a set of tools (update, install helpers, scan, sync,
contribute, validation) and needs one language as the standard for all of them.

Constraints:

- Tools ship with the repo and run from a git checkout — no build step for users.
- Developers improve tools in place and contribute changes back via PRs.
- AI agents invoke the tools; output should be compact and easy to read.
- The tools are I/O-bound (files, git, APIs), so runtime speed is not decisive.
- Target machines: Linux, macOS, Windows; audience is AI-agent developers.

## Decision

Use **Python** as the standard language for all mds-harness tools.

## Options considered

| Option          | Verdict    | Why |
| --------------- | ---------- | --- |
| Python          | **Chosen** | Most readable, lowest-ceremony code (easy to review and for agents to modify); runs straight from a clone (no build, no CI); strong stdlib and libs for files, YAML, git, APIs, templating; easiest to contribute to. |
| Node.js         | Rejected   | Viable and JSON-native, but only wins if the team is JS/TS-native; would add a second language and npm dependency discipline. Kept as the fallback. |
| Go              | Rejected   | Fast, small, self-contained binary — but compiled tools force contributors to rebuild, and distributing binaries from a git repo needs per-platform binaries or a CI + Releases pipeline. Overhead not justified for I/O-bound scripts. |
| Rust            | Rejected   | Same distribution overhead as Go, plus the steepest learning curve and slowest iteration — the worst fit for in-place tool improvements. |
| sh + PowerShell | Rejected   | Zero runtime, but two implementations to maintain and fragile path/symlink/YAML logic — exactly the fragility a tool should remove. |

## Why Python

- **Contribution-friendly:** devs edit `.py` files in place and open PRs — no rebuild, no toolchain.
- **Readable:** lowest ceremony, so tools stay easy to review (matches the harness readability rule).
- **Runs from a clone:** `python3 tool.py …`, with no build or CI step.
- **Right libraries:** stdlib (`pathlib`, `shutil`, `subprocess`, `json`) plus a few common deps (`PyYAML`, `requests`) cover every planned tool.
- **Agent-friendly:** agents write and review Python reliably.

## Consequences

- Tools live as Python source under `.agents/tools/` (installed into `.mds-harness/.agents/tools/`).
- Keep dependencies light or vendored so tools run without `pip install` wherever possible.
- Windows needs a one-time Python 3 install (`winget`, python.org, or the Store).
- Design decisions like this are recorded here in `docs/design/adr/` (maintainer-only, unlinked).
