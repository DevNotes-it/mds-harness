# Task

A standard unit of work.

## Steps

1. Normalize the task to `<ticket>-<slug>` (lowercase kebab). A task that
   belongs to an epic composes `<epic-slug>-<local-task-slug>` per
   [Workspace layout → Task slugs](../workspace-layout.md#task-slugs); the
   epic prefix is never repeated.
2. Create the task root, team harness worktree, and bare branch as defined in
   [Workspace layout → Task worktrees](../workspace-layout.md#task-worktrees).
3. Scaffold the task definition and, when needed, implementation plan in that
   harness worktree under `sdlc/<project-id>/`.
4. Add each project-repository worktree under the task root on demand, using
   the same bare branch name.
5. Request explicit approval before pushing or opening PR/MRs. Record the
   repository, worktree, branch, and PR/MR in the task definition's index.
6. Implement. Keep task artifacts in the task's harness worktree and code in
   the relevant project repository worktree.
7. Resume from open draft/ready PR/MRs and the task handover.
8. On close, use the task index to verify every PR/MR and worktree, flip the
   task status to done, and remove worktrees only after explicit approval.

## Gates

- Task definition required before code.
- Follow the branch and layout rules in
  [Workspace layout → Task worktrees](../workspace-layout.md#task-worktrees).
- Push, PR/MR creation, and worktree cleanup require explicit approval.
- Keep the task definition's `status` current: todo → in-progress → done.
