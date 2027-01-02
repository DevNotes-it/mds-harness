---
name: mds-start-work
description: "Start work: infer the flow from the prompt and current workspace state (epic vs task vs fast track vs spike vs hotfix), tag the task type, create the matching worktrees and bare branches, scaffold the flow's artifacts, and open draft PR/MRs after explicit approval."
---

Start work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id + short description. With no argument, ask what work to start.

1. Confirm `.mds-harness` and `.mds-harness/config.yaml` are readable. If not, tell the developer to install first (attach `install.md`), then stop.
2. Read the flows (`.mds-harness/docs/flows/README.md`), the memory contract (`.mds-harness/docs/flows/memory.md`), and the single-source worktree rules (`.mds-harness/docs/workspace-layout.md#task-worktrees`).
3. Take the context — the prompt/argument, the matching flows, and the current workspace state (open draft/ready PR/MRs, existing task roots) — and infer the flow per `.mds-harness/docs/flows/README.md`: epic, task, fast track, spike, or hotfix. An epic starts the epic flow; a task starts the task flow. If the work already exists, point to `/mds-resume-work` instead of duplicating it. Ask at most 1–2 questions if unclear. Tag the task type. Record any skip the developer declares in the task definition.
4. Resolve the project and every target repository from the config; pick `gh` or `glab` from each repository's `platform`.
5. Normalize the id per
   `.mds-harness/docs/workspace-layout.md#task-slugs` (single source of
   truth): bare `<ticket>-<slug>` for a task, bare `<epic-id>` for an epic.
6. Create the worktree root, team harness worktree, and bare branch exactly
   as defined in `.mds-harness/docs/workspace-layout.md#task-worktrees`
   (task) or `#epics` (epic).
7. Scaffold the artifacts for the flow in the locations defined in
   `.mds-harness/docs/workspace-layout.md` (Task artifacts; Epics),
   following the flow file under `.mds-harness/docs/flows/` and the memory
   contract (one owner per file).
8. Add each project-repository worktree under the root on demand, using the
   same bare branch name.
9. Request explicit approval before remote operations. After approval, commit and push the artifacts and code, open draft PR/MRs from `templates/pr-description.md` (every body starts with the `[BOT]` / `----` marker block the template carries), and record every repository, worktree, branch, and PR/MR in the flow's record (task definition index; for an epic, its README/implementation plan).
10. Report the flow, task type, worktree root, worktrees, branches, artifact paths, and draft PR/MRs.