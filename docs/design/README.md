# Design docs

mds-harness's own product and architecture documents — the records that define
what we build, why, and how it is structured.

**Audience:** maintainers of mds-harness, not its users. This folder is never
linked into user context (`AGENTS.md` does not point here), so installed
projects do not carry it as context.

## Structure

- `adr/` — Architecture Decision Records (numbered, e.g. `0001-python-for-tools.md`).
- `prd/` — Product Requirements Documents.
- `pdr/` — Product Decision Records.
- `architecture/` — architecture documents and revisions.
- `continuity.md` — handoff snapshot (current state, next steps, context) for
  resuming work on another instance; points to the living checklist in `.memory/`.

Convention: **decisions** go in `adr/` (technical) or `pdr/` (product);
**requirements** go in `prd/`; structure in `architecture/`.

User-facing documentation (how to install, use, customize) lives in the parent
`docs/` folder and is linked into context. Design docs stay here, unlinked.
