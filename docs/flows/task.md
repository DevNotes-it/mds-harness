# Task

A standard unit of work.

## Steps

1. Normalize the task to `<ticket>-<slug>` (lowercase kebab).
2. Create the task root `.worktrees/<project>/<ticket>-<slug>/`.
3. Create the team harness worktree
   `.worktrees/<project>/<ticket>-<slug>/.mds-harness` and branch
   `<ticket>-<slug>`.
4. Scaffold the task definition and, when needed, implementation plan in that
   harness worktree under
   `sdlc/<project-id>/tasks/<ticket>-<slug>/`.
5. Add each project repository worktree under the task root on demand, using
   the same bare branch name.
6. Request explicit approval before pushing or opening PR/MRs. Record the
   repository, worktree, branch, and PR/MR in the task definition's index.
7. Implement. Keep task artifacts in the task's harness worktree and code in
   the relevant project repository worktree.
8. Resume from open draft/ready PR/MRs and the task handover.
9. On close, use the task index to verify every PR/MR and worktree, flip the
   task status to done, and remove worktrees only after explicit approval.

## Gates

- Task definition required before code.
- Bare `<ticket>-<slug>` branches; no type or task prefix for new tasks.
- Push, PR/MR creation, and worktree cleanup require explicit approval.
- Keep the task definition's `status` current: todo → in-progress → done.
