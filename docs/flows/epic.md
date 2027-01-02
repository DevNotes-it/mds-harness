# Epic

Large work, split into tasks.

## Steps

1. Analyze: run the role passes — Business Analyst → Architect → QA → DevOps,
   adding Security and Researcher as needed.
2. Write the implementation plan: the map of tasks, status, and dependencies.
3. Split into tasks; each task runs the [task](task.md) flow with its id
   composed per
   [Workspace layout → Task slugs](../workspace-layout.md#task-slugs).
4. Merge the planning artifacts to `main`; the epic planning worktree (see
   [Workspace layout → Epics](../workspace-layout.md#epics)) is cleaned up
   after explicit approval.

## Gates

- Implementation plan and task definitions required.
- The implementation plan on `main` is the source of truth; unblocked tasks can
  run in parallel worktrees.