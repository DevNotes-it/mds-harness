---
name: mds-resume-work
description: "Resume work from open draft/ready PR/MRs, task worktrees, task indexes, and handovers; suggest the next step."
---

Resume work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id. With no argument, list in-progress work and ask which to resume.

1. Read the Coordinator, the memory contract (`.mds-harness/docs/flows/memory.md`), and the single-source worktree rules (`.mds-harness/docs/workspace-layout.md#task-worktrees`).
2. Query the team harness repository and configured project repositories through their GitHub or GitLab platform for open draft and ready PR/MRs. Group results by task or epic where the branch or task metadata identifies it.
3. Also inspect task-root worktrees and the shared `.mds-harness/sdlc/` fallback for tasks that have no PR/MR yet, using the paths defined in the single-source worktree rules.
4. Match `owner` against `developer.name` in `.mds-user-config.yaml`; the task `owner` is the owner's name and surname. If no identity is saved, list tasks without the owner filter and say so.
5. For the chosen task, read its `handover.md` and `task-definition.md` from the task's harness worktree; do not load other agents' memory. For an epic, read its `summary.md` and `implementation-plan.md` instead (an epic has no task handover); its tasks resume individually through this command.
6. If the task worktree is missing, recreate it from the PR/MR branch at the task-root path. Never silently overwrite or reset an existing worktree or branch.
7. Suggest the next step from the implementation plan and handover; confirm before acting.
8. Report the task state, next step, and anything blocked. If the platform API is unavailable or offline, report that limitation rather than claiming task state was verified.
