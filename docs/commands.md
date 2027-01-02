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
  PR/MR to your team repo (body starts with the `[BOT]` marker block) — never
  upstream.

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
  (`templates/contribution.md`); the body starts with the `[BOT]` marker
  block. Never pushes to the team repo or the upstream
  directly; never modifies the installed `.mds-harness/`.
- Serves the self-improvement "contribute upstream" path.

## Work lifecycle

The Coordinator drives three commands that move a ticket through the SDLC
(`docs/flows/`). Each records the developer's skips and decisions in the task
definition. New tasks follow the single-source task-worktree rules in
[Workspace layout → Task worktrees](workspace-layout.md#task-worktrees).

### `/mds-start-work [ticket] [description]`

Start work.

- Infers the flow and task type from the description and the current
  workspace state (asks 1–2 questions only if unclear); a bug fix is a
  `bug` type inside the task or fast-track flow, not its own flow;
  existing work points to `/mds-resume-work`.
- Resolves the document gates in
  [SDLC flows → Gates](flows/README.md#gates-when-each-document-is-required)
  and scaffolds them or records the developer's skip.
- Creates the matching worktree root and bare branch exactly as defined in
  [Workspace layout → Task worktrees](workspace-layout.md#task-worktrees)
  (task) or [Epics](workspace-layout.md#epics) (epic), adding
  project-repository worktrees on demand.
- Scaffolds the flow's artifacts in the harness worktree at the locations
  defined in
  [Workspace layout → Task worktrees](workspace-layout.md#task-worktrees).
- Requests explicit approval before pushing or opening draft PR/MRs (bodies
  start with the `[BOT]` marker block), then records the repository and
  PR/MR index.

### `/mds-resume-work [ticket]`

Resume work.

- With no argument: lists open draft/ready PR/MRs and in-progress task-root
  worktrees, and asks which to resume.
- Reads the selected task's `handover.md` (the resume point) and suggests the
  next step.
- Recreates a missing task worktree from its PR branch; it does not overwrite
  or reset an existing worktree.

### `/mds-close-work [ticket]`

Close work.

- Uses the task definition's repository index to confirm every PR/MR is merged
  or closed and everything is pushed.
- Drains and renders metrics from the task's harness worktree, then adds the
  `mds_metrics.py summary` output to close notes; missing metrics does not
  block closure.
- Removes the task worktrees and prunes only after explicit approval; flips the
  task status to done.
- If not pushed: asks; an override is recorded in the task definition.
