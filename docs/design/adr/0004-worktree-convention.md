# 0004: Per-task multi-repository worktrees

| Field      | Value |
| ---------- | ----- |
| Status     | Proposed |
| Date       | 2026-12-29 |
| Decided by | Dariusz Luber |
| Scope      | MDS Harness task layout, aligned branches, draft PRs, resume, and metrics attribution |

## Context

The flow documentation and the metrics resolver currently describe different
layouts. The flows create one in-repository `.worktrees/<ticket>-<slug>` worktree,
while metrics expects `.worktrees/<project>/<task>/<repo>`. Task definitions and
other planning artifacts are read from the shared `.mds-harness/sdlc/` tree.

The developer wants every task to have its own team harness worktree as well as
worktrees for the project repositories involved in that task. Task definitions,
implementation plans, memory, and task metrics should live in that task's
`.mds-harness` worktree. Branches should be aligned across repositories, and
open draft PRs/MRs should provide a way to resume this work after sessions end.

This ADR records the design and migration constraints. It does not implement the
flow, command, resolver, or migration changes.

## Decision

### Task and worktree layout

For a task identified by `<ticket>-<slug>` in project `<project>`, use:

```text
.worktrees/<project>/<ticket>-<slug>/
  .mds-harness/       # team harness repository worktree
  <repo>/             # project repository worktree, added as needed
```

Every new task gets a `.mds-harness` worktree when the task is started, because
the task definition and planning artifacts are written there. A project
repository gets a worktree when that repository enters the task's scope; the
number of project worktrees is therefore not fixed in advance.

The branch name in **every** repository is the bare `<ticket>-<slug>`; it does
not have a `task/`, `feat/`, `docs/`, or `fix/` prefix. Existing prefixed branches
are not renamed by this decision.

### Artifact location

For new tasks, canonical task artifacts live at:

```text
.worktrees/<project>/<ticket>-<slug>/.mds-harness/
  sdlc/<project>/tasks/<ticket>-<slug>/
```

This includes the task definition, implementation plan, handover, per-session
memory, and task `metrics.jsonl`. The shared `.mds-harness/sdlc/` tree is not the
primary location for new in-progress task artifacts.

### Start, commits, and draft PRs/MRs

The start-work flow will:

1. Create the task definition and plan before implementation code.
2. Create the task's team harness worktree and bare `<ticket>-<slug>` branch.
3. Create project-repository worktrees on demand, using the same branch name.
4. Commit and push the initial task artifacts, then open a draft PR/MR for the
   team harness repository.
5. Open a draft PR/MR for each project repository that receives task commits,
   and keep those PRs/MRs current as work is committed and pushed.

A repository with no commits cannot have a GitHub/GitLab pull request; its draft
PR/MR is opened after its first commit. Draft PRs/MRs across the repositories are
then grouped by task when work is resumed.

The requested automation does not override the repository safety rule: a push or
PR creation still requires the developer's explicit approval. The start flow must
obtain that approval before performing remote operations.

### Repository and PR index

Each task definition must include a repository index covering the team harness
repository and every project repository added to the task. For each entry, record
the repository URL, local worktree path, branch name, and PR/MR number or URL. A
repository without commits has no PR/MR yet; record that explicitly and add the
PR/MR after its first commit.

Update the index when a repository, branch, or PR/MR changes state. On resume,
use it to identify which repositories and branches to clone or recreate. On
close/archive, use it to verify that every PR/MR is closed and every related
worktree has been removed.

### PR-driven resume

`/mds-resume-work` will use open draft and ready PRs/MRs as the index of
in-progress work instead of relying only on shared `sdlc/` files:

1. Query the team harness repository and configured project repositories through
   their GitHub or GitLab platform.
2. Present the open PRs/MRs, including drafts, grouped by task where possible.
3. Let the developer choose which task to resume.
4. Use the selected PR's branch and task metadata to find or recreate the
   corresponding worktree. A missing worktree is recreated from the PR branch;
   it is not silently overwritten or reset.

An offline or API-unavailable fallback must report the limitation rather than
claim that task state was verified.

### Metrics and task resolution

`resolve_task_from_cwd` must support working directories in either the
`.mds-harness` worktree or a project-repository worktree. Given
`.worktrees/<project>/<task>/<repo>`, it resolves the task artifacts to:

```text
.worktrees/<project>/<task>/.mds-harness/sdlc/<project>/tasks/<task>/
```

The resolver must use the workspace/task root explicitly; it must not assume
that `sdlc/` is inside the current project repository. Metrics output and its
watermark state must be keyed so that separate task worktrees cannot collide.

### Existing tasks and migration

This change does not authorize destructive migration. Existing tasks and
prefixed branches remain supported during a transition:

- The resolver reads the per-task artifact location first and falls back to the
  existing shared `.mds-harness/sdlc/<project>/tasks/<task>/` location.
- A migration, when approved, creates the task's harness worktree, copies the
  artifacts, updates the task definition and branch metadata, and opens the
  corresponding PR/MR.
- Shared artifacts are removed only after the migration is merged and verified,
  with separate approval. No automatic branch renaming or deletion is part of
  this ADR.

## Options considered

| Option | Verdict | Why |
| --- | --- | --- |
| Keep one shared harness checkout and shared `sdlc/` artifacts | Rejected | Does not provide the requested per-task harness worktree or artifact isolation. |
| Per-task harness worktree but shared task artifacts | Rejected | Does not satisfy the developer's artifact-location decision. |
| Per-task artifacts with PR-driven resume | **Chosen** | Matches the requested layout while giving in-progress work a discoverable index. |
| Type-prefixed branches such as `feat/<ticket>-<slug>` | Rejected | The developer selected the bare `<ticket>-<slug>` convention for new tasks. |
| Automatic pushes and PR creation without approval | Rejected | Violates the existing safety rule. |

## Consequences

- Each task can require several worktrees and draft PRs/MRs; setup and cleanup
  become more expensive.
- New task artifacts are not visible in the shared checkout until the relevant
  branch is merged and the checkout is updated.
- Resume depends on PR/MR API access and authentication; an offline fallback is
  required.
- Metrics resolution, watermark state, tests, and documentation must change
  together to avoid losing task attribution.
- Existing tasks need an explicit, non-destructive migration path.

## Open points for ADR review and implementation

- Confirm the GitHub and GitLab APIs used for draft PR/MR creation and listing.
- Define how PRs are grouped when several repositories use the same branch name.
- Define the offline resume fallback and the watermark-state schema.
- Confirm which existing tasks, if any, will be migrated and when.
