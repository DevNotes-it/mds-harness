# Agent memory and handoffs

How agents and subagents store memory for a task or epic. The goal: no edit
conflicts and no context contamination. Three rules: **one owner per file, one
question per brief, one compact result per handoff.**

## Where memory lives

Every memory belongs to the work it concerns — under that work's task-root
harness worktree.

```text
.worktrees/<project>/<ticket>-<slug>/.mds-harness/
  sdlc/<project-id>/tasks/<ticket>-<slug>/
    task-definition.md           # Coordinator-owned — the task's contract
    implementation-plan.md
    handover.md                  # the single resume point
    memory/
      <agent-slug>/
        <session-id>.md          # per-session working memory
```

Epic artifacts use the task root's harness worktree in the same way:

```text
.worktrees/<project>/<ticket>-<slug>/.mds-harness/
  sdlc/<project-id>/epics/<ticket>-<slug>/
    README.md
    implementation-plan.md
    summary.md
    memory/
      <role>.md                  # ba / architect / qa / devops / security / research
    decisions/
```

The shared `.mds-harness/sdlc/` tree remains a fallback for tasks created
before this convention; it is not the primary location for new task memory.

## One owner per file (no edit conflicts)

| File | Owner |
| --- | --- |
| `task-definition.md`, `handover.md`, `summary.md`, `implementation-plan.md`, `decisions/` | Coordinator only |
| `memory/<role>.md` (epic analysis) | That role only |
| `memory/<agent>/<session>.md` (task work) | That agent, that session only |

Two sessions never write the same file. The Coordinator is the only writer of
the shared, canonical documents.

## Scoped reads (no contamination)

The Coordinator controls what enters each pass. Dispatch every pass with a brief:

| Brief item | Provide |
| --- | --- |
| Objective | One question or deliverable, and why now |
| Scope | Flow phase, repository, task/worktree, in-scope ids |
| Starting sources | Exact paths/links + sections; the prior handoff to use |
| Exclusions | Unrelated repos, docs, decisions that are out of scope |
| Output | Expected concise result + the artifact location |

- Agents read only what the brief names — not the whole tree, and not a whole
  document when a section answers it.
- An agent reads its own task/epic dir; it never loads another agent's `memory/`
  or another task's dir.
- If the brief's sources are insufficient, ask the Coordinator to expand scope —
  do not wander into unrelated docs.

## Compact handoffs (no context transfer)

- An agent returns a compact, sourced result to the Coordinator: the conclusion
  first, confirmed findings separated from proposals, the relevant ids/risks/
  questions, source paths, and what was not checked.
- A handoff is NOT a transfer of the conversation or another agent's context.
- A dependent pass gets only the concise relevant findings + source links; it
  reads the cited material, not every prior agent's notes.
- The `handover.md` is the only shared resume point. It carries what the next
  step needs, so the next task does not read prerequisite agent memory.

## Session tracking

Each `memory/<agent>/<session>.md` records its session id and the parent session
(the delegator), for audit.