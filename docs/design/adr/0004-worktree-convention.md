# 0004: Per-task multi-repository worktrees

| Field      | Value |
| ---------- | ----- |
| Status     | Accepted |
| Date       | 2026-12-29 |
| Decided by | Dariusz Luber |
| Scope      | MDS Harness task layout, aligned branches, draft PRs, resume, and metrics attribution |

## Context

The flow documentation and the metrics resolver originally described different
layouts. The flows created one in-repository worktree, while metrics expected
project-aware task worktrees. Task definitions and other planning artifacts
were read from the shared `.mds-harness/sdlc/` tree.

The developer wants every task to have its own team harness worktree as well
as worktrees for the project repositories involved in that task. Task
definitions, implementation plans, memory, and task metrics should live in
that task's `.mds-harness` worktree. Branches should be aligned across
repositories, and open draft PRs/MRs should provide a way to resume this work
after sessions end.

## Decision

Adopt per-task multi-repository worktrees. The normative layout, branch
naming, artifact location, resolver precedence, repository index, PR-driven
resume, and lifecycle safety rules are defined once in
[Workspace layout → Task worktrees](../../workspace-layout.md#task-worktrees).

This ADR records the decision and its constraints; it does not restate the
layout. Flow, command, PRD, and metrics documentation must link to that
section rather than duplicate it.

Key decision points:

- Every new task gets a team harness worktree and a project worktree for each
  repository in scope.
- Every repository uses the same bare `<ticket>-<slug>` branch name.
- New task artifacts live in the task's harness worktree, not the shared tree.
- Resume uses open draft and ready PR/MRs as well as task metadata.
- Push, PR/MR creation, merge, and cleanup remain explicit approval gates.
- Existing shared layouts remain supported as non-destructive fallbacks.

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

## Open implementation points

- Confirm the GitHub and GitLab APIs used for draft PR/MR creation and listing.
- Define how PRs are grouped when several repositories use the same branch name.
- Define the offline resume fallback and the watermark-state schema.
- Confirm which existing tasks, if any, will be migrated and when.
