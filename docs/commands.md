# Commands

After installation these slash commands are available (prefix `mds-`). Each one
asks before it changes anything and reports what it did.

## `/mds-update [version]`

Move `.mds-harness` to a new release via the manifest-driven update tool
(`.agents/tools/update/mds_update.py`).

- **Argument:** a version tag; with none, the latest release.
- `plan` (dry run) shows current → target, the managed paths that will be
  replaced, the team data preserved, and the config bump; asks for approval.
- `apply` stages the release, backs up managed paths, replaces them, bumps
  `harness.version` / `previous_version` / `updated`, and verifies. Team data
  (`config.yaml`, `sdlc/`, `customizations/`, `repos-data/`) is never touched.
- Re-runs the install steps (idempotent), then commits on a branch and opens a
  PR/MR to your team repo — never upstream.

## `/mds-sync`

Keep the workspace healthy. All real work happens in worktrees, so the main
checkouts stay pristine.

- Puts `.mds-harness` and every configured repository on its default branch,
  clean and up to date (`git pull --ff-only`; never discards or force-pushes).
- Reconciles the install (re-runs setup + verify so the effective set and ADE
  wiring match the saved selection).
- Registers cloned repositories that are not in `config.yaml` yet — scans at
  any depth, so repositories inside group subfolders are found (proposes
  entries for approval; asks each one's platform, with a host-based suggestion
  that is never applied without confirmation).
- Reconciles the structure: if `config.yaml` no longer matches the on-disk
  layout (reorganized folders), reports the drift and offers to update
  `directory` to match disk (with approval); offers to clone configured
  repositories whose folder is missing.

## `/mds-config`

Change settings, then re-run setup + verify.

- **ADE selection** (`.mds-user-config.yaml`, local): add or remove ADEs
  (`opencode`, `claude-code`, `copilot-cli`, `vscode`, `cursor`, `omp`).
- **Repository list** (`.mds-harness/config.yaml`, team): add or change entries
  (proposes the YAML for approval before writing).

## Projects

Manage the `projects` list in `.mds-harness/config.yaml`. Both commands show
the exact YAML change and ask for approval before writing, preserving
comments and order; both offer to commit the change to the team repository —
never pushing without approval.

### `/mds-project-create`

Create a project and assign repositories to it.

- Asks for `id` (lowercase kebab), `name`, and `description`.
- Suggests repository groupings from the folder structure (e.g. everything
  under `backend/`); registers a repository first if one is needed but not
  registered yet (platform asked, never guessed).

### `/mds-project-edit`

Edit an existing project.

- Change `name`, `description`, or the `docs` location; add or remove
  repository membership.
- Removing a reference or a whole project never deletes repositories or
  folders; removing a project needs explicit confirmation.

## `/mds-changelog [repo]`

Generate a changelog from Conventional Commits.

- **Argument:** a repository `common_name` or a path; with none, the current
  repository.
- Runs the deterministic tool
  `.mds-harness/.agents/tools/changelog/mds_changelog.py` (`--from <tag>` to
  scope to a release, `--json` for structured output).
- Formats the result with the `changelog-format` skill, then offers to write and
  commit `CHANGELOG.md` — never pushes without approval.

## `/mds-contribute`

Contribute an improvement to the MDS Harness upstream
(`harness.source_repository`) through a fork + PR/MR, using your own `gh` /
`glab` login.

- **Argument:** optional. With none, contribute a staged self-improvement from
  `customizations/selfimprovements/`; with a path or description, contribute
  that change.
- Confirms the platform from the `source_repository` URL host (never guessed)
  and checks `gh` / `glab` login before forking.
- Forks and clones into a scratch directory outside the project root; applies
  the change on a `contribute/<name>` branch and commits with Conventional
  Commits.
- Opens the PR/MR against the upstream with the contribution template
  (`templates/contribution.md`). Never pushes to the team repo or the upstream
  directly; never modifies the installed `.mds-harness/`.
- Serves the self-improvement "contribute upstream" path.

## Work lifecycle

The Coordinator drives three commands that move a ticket through the SDLC
(`docs/flows/`). Each records the developer's skips and decisions in the task
definition.

### `/mds-start-work [ticket] [description]`

Start work on a ticket.

- Infers the flow from the description (asks 1–2 questions only if unclear) and
  tags the task type.
- Creates the worktree `.worktrees/<ticket>-<slug>` and branch, and scaffolds
  artifacts under `sdlc/`.
- Opens a draft PR/MR from `templates/pr-description.md`.

### `/mds-resume-work [ticket]`

Resume work.

- With no argument: lists in-progress tasks (owner + status under `sdlc/`) and
  asks which to resume.
- Reads the task's `handover.md` (the resume point) and suggests the next step.

### `/mds-close-work [ticket]`

Close work.

- Confirms done + everything pushed; merges or closes the PR/MR.
- Renders `metrics.md` from an existing task `metrics.jsonl` and adds the
  `mds_metrics.py summary` output to close notes before worktree cleanup;
  missing metrics does not block closure.
- Removes the worktree and prunes; flips the task status to done.
- If not pushed: asks; an override is recorded in the task definition.
