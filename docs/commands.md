# Commands

After installation these slash commands are available (prefix `mds-`). Each one
asks before it changes anything and reports what it did.

## `/mds-update [version|branch]`

Move `.mds-harness` to a new release.

- **Argument:** a version tag or branch; with none, the latest release.
- Reads `harness.version` and `harness.source_repository` from `config.yaml`.
- Shows the current → target and the exact commands, then asks for approval.
- Checks out the target, updates the `harness` block (`previous_version`,
  `version`, `updated`), and re-runs the install steps (idempotent).
- Offers to commit + push the config change to your team repo — never upstream.

## `/mds-sync`

Keep the workspace healthy. All real work happens in worktrees, so the main
checkouts stay pristine.

- Puts `.mds-harness` and every configured repository on its default branch,
  clean and up to date (`git pull --ff-only`; never discards or force-pushes).
- Reconciles install links (re-runs setup + verify).
- Registers sibling repositories that are not in `config.yaml` yet (proposes
  entries for approval) and offers to clone configured ones that are missing.

## `/mds-config`

Change settings, then re-run setup + verify.

- **ADE selection** (`.mds-user-config.yaml`, local): add or remove ADEs
  (`opencode`, `claude-code`, `copilot-cli`, `vscode`, `cursor`, `omp`).
- **Repository list** (`.mds-harness/config.yaml`, team): add or change entries
  (proposes the YAML for approval before writing).

## `/mds-changelog [repo]`

Generate a changelog from Conventional Commits.

- **Argument:** a repository `common_name` or a path; with none, the current
  repository.
- Runs the deterministic tool
  `.mds-harness/.agents/tools/changelog/mds_changelog.py` (`--from <tag>` to
  scope to a release, `--json` for structured output).
- Formats the result with the `changelog-format` skill, then offers to write and
  commit `CHANGELOG.md` — never pushes without approval.
