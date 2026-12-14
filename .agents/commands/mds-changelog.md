---
name: mds-changelog
description: "Generate a changelog from Conventional Commits for a repository: run the deterministic tool, format it with the changelog-format skill, then offer to save and commit it."
---

Generate a changelog for a repository from its Conventional Commits.

**Argument:** an optional repository — a `common_name` from `.mds-harness/config.yaml` or a filesystem path. With no argument, use the current repository if this directory is a git repo; otherwise ask which repository.

1. Resolve the target repository:
   - A `common_name` in the config `repositories` list → its `directory`.
   - A path → use it directly.
   - No argument → if the current directory is a git repo, use it; otherwise list the config `common_name`s and ask the developer.
2. Run the deterministic tool — it parses history and groups commits; no agent judgment belongs here:
   `python3 .mds-harness/.agents/tools/changelog/mds_changelog.py <repo>`
   Scope to a release with `--from <tag>` when the developer wants a release changelog; add `--json` when a structured list is needed.
3. Apply the `changelog-format` skill (`.mds-harness/.agents/skills/changelog-format/SKILL.md`) to present the result readably and consistently.
4. Show the developer the changelog. Do not write anything yet.
5. On approval, offer to write `CHANGELOG.md` in the target repository and/or commit it with a Conventional Commit. Never push without explicit approval.