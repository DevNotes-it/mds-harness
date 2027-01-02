---
name: mds-close-work
description: "Close work: verify the task index is done and pushed, merge or close its PR/MRs, remove task worktrees and prune after explicit approval, and flip the task status."
---

Close work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id. With no argument, list closeable tasks and ask which to close.

1. Read the Coordinator, the memory contract (`.mds-harness/docs/flows/memory.md`), and the single-source worktree rules (`.mds-harness/docs/workspace-layout.md#task-worktrees`).
2. Resolve the task's harness worktree and artifact directory before cleanup using the paths and fallback order defined in the single-source worktree rules.
3. Confirm the work is done: acceptance met, gates green, and every PR/MR in the task definition's repository index is merged or intentionally closed. For an epic, confirm every task in its implementation plan is done and merged before closing the epic.
4. Make a best-effort terminal drain for trigger-backed sources with the workspace-installed tool `.mds-harness/.agents/tools/metrics/mds_metrics.py`. Use the resolved task directory and the repository worktree recorded in the task index (or the task's `.mds-harness` worktree when no project repository is recorded): run `flush --source opencode --task <task-dir> --worktree <repo-worktree>`, then the same for `--source omp` and `--source claude-code`, ignoring individual drain failures.
5. Run `render` and `summary` for the resolved task directory and add the compact output to close notes. If no metrics were captured, record that and continue without failing closure.
6. Include generated `metrics.jsonl` / `metrics.md` and the close-note summary in the task-status branch and commit; do not leave generated metrics uncommitted.
7. Verify everything is pushed across every repository in the task index: no unpushed commits and no untracked work that matters.
8. If not pushed, ask. If the developer overrides and cleans up anyway, record the override in the task definition.
9. Merge or close the PR/MRs. Remove the task worktrees and run `git worktree prune` only after explicit approval; for an epic, clean up all its task worktrees.
10. Flip the task status to done in the artifacts via a branch → PR/MR → merge; record the close.
11. Report what was merged or closed, cleaned up, and any recorded overrides.
