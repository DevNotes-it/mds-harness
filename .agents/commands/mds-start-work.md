---
name: mds-start-work
description: "Start work on a ticket: infer or take the flow, tag the task type, create the task worktrees and bare branches, scaffold artifacts in the task harness worktree, and open draft PR/MRs after explicit approval."
---

Start work on a ticket. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id + short description. With no argument, ask what work to start.

1. Confirm `.mds-harness` and `.mds-harness/config.yaml` are readable. If not, tell the developer to install first (attach `install.md`), then stop.
2. Read the flows (`.mds-harness/docs/flows/README.md`), the memory contract (`.mds-harness/docs/flows/memory.md`), and the single-source worktree rules (`.mds-harness/docs/workspace-layout.md#task-worktrees`).
3. Infer the flow from the description (ask at most 1–2 questions if unclear); tag the task type. Record any skip the developer declares in the task definition.
4. Resolve the project and every target repository from the config; pick `gh` or `glab` from each repository's `platform`.
5. Normalize to `<ticket>-<slug>` (lowercase kebab). When the task belongs
   to an epic, compose `<epic-slug>-<local-task-slug>` per
   `.mds-harness/docs/workspace-layout.md#task-slugs`; never repeat the
   epic prefix.
6. Create the task root, team harness worktree, and bare branch exactly as defined in `.mds-harness/docs/workspace-layout.md#task-worktrees`.
7. Scaffold the artifacts under that harness worktree's `sdlc/<project-id>/`, following the memory contract (one owner per file).
8. Add each project-repository worktree under the task root on demand, using the same bare branch name.
9. Request explicit approval before remote operations. After approval, commit and push the task artifacts and code, open draft PR/MRs from `templates/pr-description.md` (every body starts with the `[BOT]` / `----` marker block the template carries), and record every repository, worktree, branch, and PR/MR in the task definition's index.
10. Report the flow, task type, task root, worktrees, branches, artifact paths, and draft PR/MRs.
