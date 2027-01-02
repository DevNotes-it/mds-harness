# Epic

Large work, split into tasks.

## Steps

1. Analyze: run the role passes — Business Analyst → Architect → QA → DevOps,
   adding Security and Researcher as needed.
2. Write the implementation plan: the map of tasks, status, and dependencies.
3. Split into tasks in the implementation plan; each task's id is composed
   per [Workspace layout → Task slugs](../workspace-layout.md#task-slugs).
4. Merge the planning artifacts to `main`; the epic planning worktree (see
   [Workspace layout → Epics](../workspace-layout.md#epics)) is cleaned up
   after explicit approval.
5. After the plan is on `main`, each task runs the [task](task.md) flow in
   its own task worktree, per
   [Workspace layout → Epics](../workspace-layout.md#epics).

## Gates

- Implementation plan and task definitions required.
- Resolve the document gates in
  [SDLC flows → Gates](README.md#gates-when-each-document-is-required):
  PRD before building an epic with product scope; ADRs for its
  cross-cutting architecture/stack/policy decisions. A skipped document is
  recorded in the epic's `decisions/` or summary as the developer's
  decision.
- The implementation plan on `main` is the source of truth; unblocked tasks can
  run in parallel worktrees.