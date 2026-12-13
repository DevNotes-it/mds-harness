---
name: mds-close-work
description: "Close work: verify done and everything pushed, merge or close the PR/MR, remove the worktree and prune, flip the task status; record any override."
---

Close work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id. With no argument, list closeable tasks and ask which to close.

1. Read the Coordinator and the memory contract (`.mds-harness/docs/flows/memory.md`).
2. Confirm the work is done: acceptance met, gates green, and the PR/MR merged (or the developer chooses to close it).
3. Verify everything is pushed: no unpushed commits and no untracked work that matters, in both the code repository and the harness repository.
4. If not pushed, ask. If the developer overrides and cleans up anyway, record the override in the task definition.
5. Merge or close the PR/MR; remove the worktree and `git worktree prune`; for an epic, clean up all its task worktrees.
6. Flip the task status to done in the artifacts via a branch → PR/MR → merge; record the close.
7. Report what was merged or closed, cleaned up, and any recorded overrides.