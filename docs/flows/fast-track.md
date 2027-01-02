# Fast track

A small change or fix that fits in one focused change. The lightest flow.

## Steps

1. Normalize the change to a task id per
   [Workspace layout → Task slugs](../workspace-layout.md#task-slugs).
2. Create the task root, team harness worktree, and aligned bare branches as
   defined in [Workspace layout → Task worktrees](../workspace-layout.md#task-worktrees).
3. Scaffold a simplified task definition in the flow's artifact location
   (see [Workspace layout → Task worktrees](../workspace-layout.md#task-worktrees)):
   id, title, status, owner, branch, links, and a one-line goal. The task
   directory is required so metrics attribute to this work.
4. Implement the change in the relevant project-repository worktree.
5. Request explicit approval before pushing or opening a draft PR/MR.
6. Review, merge, then remove the worktrees and prune after explicit approval.

## Gates

- A simplified task definition is required in the task harness worktree —
  the task directory is needed for metrics attribution; the PR/MR is the
  review record.
- Every new task still follows
  [Workspace layout → Task worktrees](../workspace-layout.md#task-worktrees).
- The document gates in
  [SDLC flows → Gates](README.md#gates-when-each-document-is-required) still
  apply: if the change turns out to need a PRD or ADR, escalate to the
  [task](task.md) flow and record the decision in the simplified task
  definition.
- If the change grows beyond a small fix, escalate to the [task](task.md) flow.
