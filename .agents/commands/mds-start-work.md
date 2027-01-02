---
name: mds-start-work
description: "Start work: infer the flow and task type from the prompt and current workspace state — flows by size (epic/task/fast track/spike/hotfix), types by nature (quick-fix/bug/feature/chore/refactor/docs/devops; a bug fix is a type inside a flow, not its own flow) — then create the matching worktrees and bare branches, scaffold the flow's artifacts and any gated documents, and open draft PR/MRs after explicit approval."
---

Start work. Act as the Coordinator (`.mds-harness/.agents/agents/coordinator.md`).

**Argument:** an optional ticket id + short description. With no argument, ask what work to start.

1. Confirm `.mds-harness` and `.mds-harness/config.yaml` are readable. If not, tell the developer to install first (attach `install.md`), then stop.
2. Read the flows (`.mds-harness/docs/flows/README.md`), the memory contract (`.mds-harness/docs/flows/memory.md`), and the single-source worktree rules (`.mds-harness/docs/workspace-layout.md#task-worktrees`).
3. Take the context — the prompt/argument, the matching flows, and the
   current workspace state (open draft/ready PR/MRs, existing task roots) —
   and infer the flow and task type per
   `.mds-harness/docs/flows/README.md`: flows by size (epic, task, fast
   track, spike, hotfix), types by nature (quick-fix, bug, feature, chore,
   refactor, docs, devops). A bug fix is a `bug` type inside the task (or
   fast-track) flow, not a flow of its own. An epic starts the epic flow; a
   task starts the task flow. If the work already exists, point to
   `/mds-resume-work` instead of duplicating it. Ask at most 1–2 questions
   if unclear. Record any skip the developer declares in the selected
   flow's record (each flow file states where).
4. Resolve the project and every target repository from the config; pick `gh` or `glab` from each repository's `platform`.
5. Normalize the id per
   `.mds-harness/docs/workspace-layout.md#task-slugs` (task) or `#epics`
   (epic) — single source of truth.
6. Create the worktree root, team harness worktree, and bare branch exactly
   as defined in `.mds-harness/docs/workspace-layout.md#task-worktrees`
   (task) or `#epics` (epic).
7. Scaffold the flow's planning artifacts (task definition, implementation
   plan, epic summary/findings, user stories, meeting notes) in the team
   harness worktree's `sdlc/` tree at the locations defined in
   `.mds-harness/docs/workspace-layout.md` (Task artifacts; Epics). Resolve
   the repository document gates (ADR/PRD/PDR/architecture) from the target
   repo's `docs` config per `.mds-harness/docs/configuration.md`. Follow
   the memory contract (one owner per file); record any skipped document in
   the selected flow's record as the developer's decision.
8. Add each project-repository worktree under the root on demand, using the
   same bare branch name.
9. Request explicit approval before remote operations. After approval, commit and push the artifacts and code, open draft PR/MRs from `templates/pr-description.md` (every body starts with the `[BOT]` / `----` marker block the template carries), and record every repository, worktree, branch, and PR/MR in the flow's record (task definition index; for an epic, the README/implementation plan/decisions defined in `flows/memory.md`).
10. Report the flow, task type, worktree root, worktrees, branches, artifact paths, and draft PR/MRs.