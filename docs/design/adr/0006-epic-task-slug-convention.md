# 0006: Epic task slugs

| Field      | Value |
| ---------- | ----- |
| Status     | Accepted |
| Date       | 2027-01-02 |
| Decided by | Dariusz Luber |
| Scope      | Task ids, branch names, and artifact paths for tasks that belong to an epic |

## Context

ADR 0004 gives every task a bare `<ticket>-<slug>` id and uses the same
branch name in every repository involved. It did not define how a task
that belongs to an epic is named. Epic tasks were named ad hoc: the
`hermes-multi-project` epic's tasks used local slugs such as
`hermes-d0-architecture-decision` and shared the epic's branch. Ids did
not encode epic membership, and there was no rule for composing an id
from an epic slug and a task name. Composing naively from an existing
full task id produces duplicate prefixes such as
`hermes-multi-project-hermes-h1-homelab-foundation`.

The developer requires that an epic task use
`<epic-slug>-<local-task-slug>` (example: epic `hermes-multi-project` +
local task `d0-architecture-decision` →
`hermes-multi-project-d0-architecture-decision`), that standalone tasks
keep the existing bare `<task-slug>` convention, and that `<local-task-slug>`
be defined unambiguously.

## Decision

The normative composition rule is defined once in
[Workspace layout → Task slugs](../../workspace-layout.md#task-slugs).
This ADR records the decision and its constraints; it does not restate
the rule. Flows, commands, and metrics documentation must link to that
section rather than duplicate it.

Key decision points:

- A task that belongs to an epic uses the id
  `<epic-slug>-<local-task-slug>`, where `<epic-slug>` is the epic's own
  id and `<local-task-slug>` is the task-specific **suffix** in lowercase
  kebab — never an existing full task id.
- If the suffix already starts with `<epic-slug>-`, the full id is the
  suffix itself; the epic prefix is never repeated.
- Standalone tasks keep the existing bare `<ticket>-<slug>` normalization;
  a fast-track change belongs to no epic and always uses the bare form.
- Every repository involved uses the full task id as its bare branch name,
  per ADR 0004.
- Existing task ids, branches, and worktrees are never renamed, moved, or
  migrated automatically; the metrics resolver supports both forms because
  a task id is always a single task-root directory segment.
- Migrating any existing task is a separate explicit, non-destructive
  decision.

## Options considered

| Option | Verdict | Why |
| --- | --- | --- |
| `<local-task-slug>` as an existing full task id prepended with the epic slug | Rejected | Produces duplicate prefixes such as `hermes-multi-project-hermes-h1-homelab-foundation`. |
| `<local-task-slug>` as the suffix, with a repeat guard | **Chosen** | Encodes epic membership without duplication and matches the requested example. |
| Nested branches such as `epic/<epic-slug>/<local-slug>` | Rejected | Conflicts with ADR 0004's bare branch convention. |
| Automatic renaming of existing epic tasks | Rejected | Violates the non-destructive legacy rule; migration needs explicit approval. |

## Consequences

- Epic task ids and branches are longer; the full id is the single
  identifier used in task-root paths, branch names, `sdlc/` directories,
  and the task index.
- Nothing parses a task id into ticket and slug parts, so tools that treat
  the id as one directory or branch segment are unaffected.
- Existing hermes-style ids (`hermes-d0-architecture-decision`, …) remain
  valid legacy ids; epic membership is recorded in the task definition and
  implementation plan, not in the id.
- The `/mds-update` release step installs the convention into installed
  workspaces; it runs only after this change is merged and released, as a
  separate approved step.