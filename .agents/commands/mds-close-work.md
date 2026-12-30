---
name: mds-close-work
description: "Close work: verify done and everything pushed, merge or close the PR/MR, remove the worktree and prune, flip the task status; record any override."
---

Close work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id. With no argument, list closeable tasks and ask which to close.

1. Read the Coordinator and the memory contract (`.mds-harness/docs/flows/memory.md`).
2. Confirm the work is done: acceptance met, gates green, and the PR/MR merged (or the developer chooses to close it).
3. Resolve the task artifact directory before worktree cleanup. First make a best-effort terminal drain for the trigger-backed sources: run `python3 .mds-harness/.agents/tools/metrics/mds_metrics.py flush --source opencode --auto`, then the same for `--source omp` and `--source claude-code`, ignoring individual drain failures. Then run `python3 .mds-harness/.agents/tools/metrics/mds_metrics.py render --task <task-dir>` to produce `metrics.md`, then run `python3 .mds-harness/.agents/tools/metrics/mds_metrics.py summary --task <task-dir>` and add its compact output to the close notes. If no metrics were captured, record that and continue without failing closure.
4. Include generated `metrics.jsonl` / `metrics.md` and the close-note summary in the task-status branch and commit; do not leave generated metrics uncommitted.
5. Verify everything is pushed: no unpushed commits and no untracked work that matters, in both the code repository and the harness repository.
6. If not pushed, ask. If the developer overrides and cleans up anyway, record the override in the task definition.
7. Merge or close the PR/MR; remove the worktree and `git worktree prune`; for an epic, clean up all its task worktrees.
8. Flip the task status to done in the artifacts via a branch → PR/MR → merge; record the close.
9. Report what was merged or closed, cleaned up, and any recorded overrides.