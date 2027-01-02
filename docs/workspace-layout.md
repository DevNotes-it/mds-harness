# Workspace layout

After installation, the project root looks like this:

```text
<project-root>/
  .mds-harness/                 # the MDS Harness release (origin = team repo, on main)
  .mds-user-config.yaml         # local ADE selection + developer identity (never committed)
  AGENTS.md                     # link to .agents/AGENTS.md
  .agents/                      # real dir: the materialized effective set (copies)
  .claude/ .github/ .opencode/ .cursor/   # ADE wiring to .agents/, only for selected ADEs
  <group folders>/              # optional subfolders that group repositories
    <repository>/               # a repository, at its `directory` path (e.g. backend/api)
```

Repositories are not required to sit flat at the root. Each one lives at the
`directory` path set in `.mds-harness/config.yaml`, which may include subfolders
(`backend/api`, `frontend/web`). Grouping repositories into subfolders keeps the
root clean when a workspace holds many repositories or serves several projects
from one team harness repo.

## The effective set

`.agents/` is a real directory holding the **materialized effective set**: real
copies of the harness `commands/`, `agents/`, `skills/`, and `AGENTS.md`, with
the project's customizations (`customizations/`) overriding the harness defaults
at the same relative path. The copy model is what makes customizations take
effect — the ADEs read `.agents/`, never the raw harness.

Do not edit the copies in place; they are overwritten on the next
materialization. To customize, put a file under `customizations/` (project-wide,
same relative path as the default it replaces) or `repos-data/<repo>/`
(per-repo, applied when working inside that repository), then rerun the
install's default-setup step (or `/mds-update`) to re-materialize.

The tool reports which harness originals a customization overwrote and which
files it added.

| Path | Created for | Points at |
|---|---|---|
| `AGENTS.md` | always | `.agents/AGENTS.md` |
| `.agents/` | always | the effective set (real files) |
| `.claude/commands` | `claude-code` | `../.agents/commands` |
| `.opencode/commands` | `opencode` | `../.agents/commands` |
| `.github/prompts/<name>.prompt.md` | `vscode` | `../../.agents/commands/<name>.md` |
| `.cursor/skills/<name>/SKILL.md` | `cursor` | `../../../.agents/commands/<name>.md` |

`copilot-cli` and `omp` read `AGENTS.md` and `.agents/` directly; no wiring.

## Where things live

| File | Owner | Purpose |
|---|---|---|
| `.mds-harness/config.yaml` | Team | Repositories + the `harness` source/version block. |
| `.mds-user-config.yaml` | Developer | ADE selection + developer identity; never committed. |

## Task worktrees

This section is the single source of truth for per-task worktree layout,
task id and slug naming, branch naming, artifact location, resolution
order, repository indexing, and lifecycle safety rules. ADRs 0004 and 0006
record the decisions; flows, commands, agents, PRD, and metrics
documentation link here instead of repeating the rules.

For a task with id `<task-id>` in project `<project>`, use:

```text
<project-root>/.worktrees/<project>/<task-id>/
  .mds-harness/       # team harness repository worktree
  <repo>/             # project repository worktree, added as needed
```

`<task-id>` is the bare `<ticket>-<slug>` for a standalone task, or
`<epic-slug>-<local-task-slug>` for a task that belongs to an epic (see
Task slugs below).

Every new task gets a `.mds-harness` worktree because its task definition and
planning artifacts live there. A project repository gets a worktree when it
enters the task's scope; the number of project worktrees is not fixed in
advance.

### Task slugs

Task ids are normalized to lowercase kebab. A task that belongs to an epic
uses the id `<epic-slug>-<local-task-slug>`:

- `<epic-slug>` is the epic's own id (the epic directory name).
- `<local-task-slug>` is the task-specific **suffix** in lowercase kebab —
  never an existing full task id.
- If the suffix already starts with `<epic-slug>-`, the full id is the
  suffix itself; the epic prefix is never repeated.

Example — epic `hermes-multi-project` with local task
`d0-architecture-decision`:

```text
hermes-multi-project-d0-architecture-decision
```

Standalone tasks keep the existing bare `<ticket>-<slug>` normalization;
a fast-track change belongs to no epic and always uses the bare form.

The full task id is used unchanged as the task-root directory name, the
branch name in every repository, and the `sdlc/` task directory name.
Nothing parses the id into ticket and slug parts. Existing task ids,
branches, and worktrees are never renamed or migrated automatically; both
forms resolve identically (see Legacy tasks below and ADR 0006).

### Branches

The branch name in every repository is the bare task id (see Task slugs
above). It does not have a `task/`, `feat/`, `docs/`, or `fix/` prefix.
Existing prefixed branches are not renamed by this convention.

### Task artifacts

For new tasks, canonical artifacts live at:

```text
.worktrees/<project>/<task-id>/.mds-harness/
  sdlc/<project-id>/
    tasks/<task-id>/
    spikes/<task-id>/
```

Epic artifacts live in the epic planning worktree under
`sdlc/<project-id>/epics/<epic-id>/` (see Epics below).

Task metrics belong in the task's `metrics.jsonl` and rendered `metrics.md`
under the same task directory.

### Epics

An epic is not a task. Its planning work follows the epic flow in an epic
planning worktree with the same layout as a task worktree:

```text
<project-root>/.worktrees/<project>/<epic-id>/
  .mds-harness/       # team harness repository worktree
  <repo>/             # project repository worktree, added as needed
```

The branch in every repository is the bare `<epic-id>` (see Branches and
Task slugs above). Planning artifacts live under
`sdlc/<project-id>/epics/<epic-id>/`. After planning is merged, each task
of the epic gets its own task worktree per Task slugs
(`<epic-slug>-<local-task-slug>`) and runs the task flow.

### Resolution and state

The metrics resolver supports a cwd inside the task's `.mds-harness` worktree
or a project-repository worktree. It checks artifact locations in this order:

1. Canonical task-root `.mds-harness/sdlc/` location.
2. Repository-local `sdlc/` location, when different.
3. Shared workspace `.mds-harness/sdlc/` location.

The workspace used for `.mds-harness/.metrics/state.json` is the outer project
root, not the task root. Watermark and deduplication state must remain keyed
so separate task worktrees cannot collide.

### Repository and PR index

Each task definition records every repository in the task: repository URL,
local worktree path, bare branch name, and PR/MR number or URL. A repository
without commits has no PR/MR yet; record that explicitly. Update the index when
a repository, branch, or PR/MR changes state.

On resume, open draft and ready PR/MRs are an index of in-progress work. A
missing task worktree is recreated from its PR branch at the task-root path;
an existing worktree is never silently overwritten or reset. If the platform
API is unavailable, report the limitation rather than claim the task state was
verified.

### Lifecycle and safety

- Work that changes code or SDLC artifacts starts in a worktree created per
  this section: an epic runs the epic flow in an epic planning worktree (see
  Epics above); a task starts through `/mds-start-work`, which creates the
  task root, worktrees, and branches. A request that only asks a question or
  reads state never creates worktrees.
- The root workspace checkouts — the team harness `.mds-harness/`, the
  canonical harness clone, and every registered repository directory — stay
  on their default branch. The harness is brought up to date only through
  `/mds-update`; a repository only through an explicitly approved
  fetch/merge. They are never modified directly; all changes are made in the
  task's worktrees on the task branch.
- Task artifacts are created before implementation code.
- Project worktrees are added on demand with the same bare branch name.
- Push, PR/MR creation, merge, branch deletion, and worktree cleanup require
  explicit developer approval.
- Close uses the task index to verify every PR/MR and worktree before cleanup.

### Legacy tasks

Existing tasks and prefixed branches remain supported. Shared
`.mds-harness/sdlc/` remains a fallback for tasks created before this
convention. Tasks created before the task slug convention keep their
existing bare ids; the resolver treats bare and `<epic-slug>-<local-task-slug>`
ids identically. Migrating any existing task to an epic-prefixed id is a
separate explicit decision. Migration, branch renaming, artifact copying,
and shared-artifact removal require separate explicit approval and are
never automatic.
