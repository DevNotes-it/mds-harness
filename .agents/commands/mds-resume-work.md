---
name: mds-resume-work
description: "Resume work from open draft/ready PR/MRs, task-root worktrees, task indexes, and handovers; suggest the next step."
---

Resume work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id. With no argument, list in-progress work and ask which to resume.

1. Read the Coordinator and the memory contract (`.mds-harness/docs/flows/memory.md`).
2. Query the team harness repository and configured project repositories through their GitHub or GitLab platform for open draft and ready PR/MRs. Group results by task where the branch or task metadata identifies the task.
3. Also inspect task-root worktrees under `.worktrees/<project>/<task>/` and the shared `.mds-harness/sdlc/` fallback for tasks that have no PR/MR yet.
4. Match `owner` against `developer.name` in `.mds-user-config.yaml`; the task `owner` is the owner's name and surname. If no identity is saved, list tasks without the owner filter and say so.
5. For the chosen task, read its `handover.md` and `task-definition.md` from the task's harness worktree; do not load other agents' memory.
6. If the task worktree is missing, recreate it from the PR/MR branch at the task-root path. Never silently overwrite or reset an existing worktree or branch.
7. Suggest the next step from the implementation plan and handover; confirm before acting.
8. Report the task state, next step, and anything blocked. If the platform API is unavailable or offline, report that limitation rather than claiming task state was verified.
