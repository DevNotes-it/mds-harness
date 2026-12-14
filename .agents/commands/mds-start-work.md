---
name: mds-start-work
description: "Start work on a ticket: infer or take the flow, tag the task type, create the worktree and branch, scaffold the artifacts under sdlc/, and open a draft PR/MR."
---

Start work on a ticket. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id + short description. With no argument, ask what work to start.

1. Confirm `.mds-harness` and `.mds-harness/config.yaml` are readable. If not, tell the developer to install first (attach `install.md`), then stop.
2. Read the flows (`.mds-harness/docs/flows/README.md`) and the memory contract (`.mds-harness/docs/flows/memory.md`).
3. Infer the flow from the description (ask at most 1–2 questions if unclear); tag the task type. Record any skip the developer declares in the task definition.
4. Resolve the project and target repository from the config; pick `gh` or `glab` from the repository's `platform`.
5. Normalize to `<ticket>-<slug>` (lowercase kebab). Create the worktree `.worktrees/<ticket>-<slug>` and branch in the target repository.
6. Scaffold the artifacts under `.mds-harness/sdlc/<project-id>/` for the chosen flow, following the memory contract (one owner per file).
7. Open a draft PR/MR from `templates/pr-description.md`; keep the description current during planning and implementation.
8. Report the flow, task type, worktree, branch, artifact paths, and the draft PR/MR.