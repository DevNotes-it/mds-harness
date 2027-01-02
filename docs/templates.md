# Templates

MDS Harness ships templates for the documents and settings the SDLC uses. Copy
one and fill the `{{placeholders}}` — never edit the template itself. Templates
are managed harness content: `/mds-update` replaces them, so a team-wide change
belongs upstream (see [customization](customization.md)).

## SDLC documents

In `templates/documents/`:

| Template | Use it for |
|---|---|
| `prd.md` | What a product or feature must do. |
| `pdr.md` | A product / scope / roadmap decision + impact and risks. |
| `adr.md` | An architecture decision. |
| `task-definition.md` | A trackable task on a branch (id / status / owner). |
| `implementation-plan.md` | A living, ordered checklist of work. |
| `meeting-notes.md` | A meeting's agenda, notes, decisions, and actions. |
| `user-stories.md` | User stories with acceptance criteria. |

Planning artifacts live in the task's team harness worktree; their location is
defined once in [Workspace layout → Task worktrees](workspace-layout.md#task-worktrees).

## Other templates

| Template | Use it for |
|---|---|
| `agent-memory.md` | A role's session memory: findings, decisions, handoff. |
| `handover.md` | Handing work to another session or person. |
| `pr-description.md` | A pull / merge request description. |
| `contribution.md` | A harness improvement contribution (`/mds-contribute`). |

Both PR/MR templates ship with a `[BOT]` / `----` marker at the top: the
harness agent's PR/MR descriptions and its comments/replies start with that
block, so reviewers can see they are agent-authored. This marks the harness
agent's own output only — not external review bots. Keep the marker.

## GitHub rulesets

`templates/github-rulesets/` holds reusable GitHub rulesets — for example
`protect-main-prs-only.json`, which blocks direct pushes to `main` so every
change arrives through a PR. Import one via **Settings → Rules → Rulesets →
Import a ruleset**, then paste the JSON. These are for repository owners, not
files the harness installs into projects.

## Keep content short

Fill the placeholders with short sentences, bullet points, and tables for
structured fields. The templates ship readable on purpose; keep what you write
as readable.
