# Task

A standard unit of work.

## Steps

1. Create the task definition under
   `sdlc/<project-id>/tasks/<ticket>-<slug>/`.
2. Add a plan if the work is not obvious.
3. Create the worktree `.worktrees/<ticket>-<slug>` and branch.
4. Implement.
5. Open a PR/MR using `templates/pr-description.md`, review, merge.
6. Flip the task status to done; remove the worktree and prune.

## Gates

- Task definition required before code.
- Keep the task definition's `status` current: todo → in-progress → done.