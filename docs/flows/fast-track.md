# Fast track

A small change or fix that fits in one focused change. The lightest flow.

## Steps

1. Create the worktree `.worktrees/<ticket>-<slug>` and branch.
2. Implement the change.
3. Open a draft PR/MR using `templates/pr-description.md`.
4. Review.
5. Merge, then remove the worktree and prune.

## Gates

- No task definition file is required; the PR/MR is the record.
- If the change grows beyond a small fix, escalate to the [task](task.md) flow.