---
name: mds-resume-work
description: "Resume work: show the state of the current tasks and their worktrees, and suggest the next step."
---

Resume work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id. With no argument, list in-progress tasks and ask which to resume.

1. Read the Coordinator and the memory contract (`.mds-harness/docs/flows/memory.md`).
2. Find in-progress tasks: read the task definitions under `.mds-harness/sdlc/` (filter by `owner` + `status`) and match them to their worktrees in `.worktrees/`. Match `owner` against `developer.name` in `.mds-user-config.yaml` — the task `owner` is the owner's name and surname; if no identity is saved, list tasks without the owner filter and say so.
3. For the chosen task, read its `handover.md` (the resume point) and `task-definition.md`; do not load other agents' memory.
4. Suggest the next step from the implementation plan and handover; confirm before acting.
5. Report the task state, the next step, and anything blocked.