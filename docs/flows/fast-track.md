# Fast track

A small change or fix that fits in one focused change. The lightest flow.

## Steps

1. Normalize the change to `<ticket>-<slug>` (lowercase kebab).
2. Create the task root `.worktrees/<project>/<ticket>-<slug>/` and the team
   harness worktree `.worktrees/<project>/<ticket>-<slug>/.mds-harness`.
3. Use the bare `<ticket>-<slug>` branch in the team harness and every project
   repository worktree added under the task root.
4. Implement the change in the relevant project repository worktree.
5. Request explicit approval before pushing or opening a draft PR/MR.
6. Review, merge, then remove the worktrees and prune after explicit approval.

## Gates

- No task definition file is required; the PR/MR is the record.
- Every new task still gets its own team harness worktree and aligned bare
  branches.
- If the change grows beyond a small fix, escalate to the [task](task.md) flow.
