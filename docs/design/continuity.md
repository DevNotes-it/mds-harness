# Continuity — resuming MDS Harness work

Handoff snapshot for continuing MDS Harness work on another instance or session.
It captures the current state and next steps. The living checklist stays in
`.memory/`; this doc points to it.

**Branch:** `feat/mds-install-flow` · **`main`:** untouched — all work is on the feature branch.

## How to resume

1. Clone `git@github.com:DevNotes-it/mds-harness.git` and check out `feat/mds-install-flow`.
2. Read this file, then `.memory/implementation-plan.md` (living checklist) and
   `.memory/main-features-requirements.md` (requirements + decisions + open questions).
3. Apply the content rule at the bottom before any commit/push.

## What is done (on the branch)

- Install flow + commands: `install.md`, steps (clone → retarget → ADEs → setup → verify),
  `/mds-update`, `/mds-sync`, `/mds-config`. Built; validation is the Phase 3 dry-run.
- Multi-project config: `projects` + repo→projects mapping; one team harness repo serves
  many projects (a repo can belong to several).
- Changelog: `/mds-changelog` command + Python tool + `changelog-format` skill.
- Commit convention: Conventional Commits rule shipped in `AGENTS.md`.
- `docs/design/`: structure + ADR 0001 (Python for tools) + core PRD.
- GitHub ruleset template (`templates/github-rulesets/`).

## Next steps

1. **Phase 1 — SDLC templates** (approved, unblocked): PRD, PDR, ADR, task definition
   (with `id`/`status`/`owner`/`branch` metadata), implementation plan, meeting notes,
   user stories → `templates/documents/`.
2. Phase 2 — user docs (`docs/`).
3. Phase 3 — install dry-run (can be pulled forward).
4. Phases 4–7 — gates/flows/fast track, per-repo doc definitions, customization + update
   tool + skills wiring, contribution tool.

Full ordered checklist + merge gate: `.memory/implementation-plan.md`.

## Key context

- **Main rule:** quality + standards without slowing work down.
- **Readability:** short sentences, bullets, easy to review, not too long.
- **Docs:** always up to date; document only what exists.
- **Tools:** Python (ADR 0001); deterministic work = tool, not agent steps (token efficiency).
- **Commits:** Conventional Commits `type(scope): subject`.
- **Work model:** main checkouts stay pristine; work in worktrees; draft PR/MR auto-created.
- **Update:** manifest model (managed/excluded + staged copy + backup + re-run setup + PR).
- **Self-improvement:** stage in `customizations/selfimprovements/`; never edit harness files in place.

## Open questions

- **Task-artifact location** — project repos on task branches vs a dedicated area vs
  team-harness branches. Blocks `/mds-my-current-tasks` (§14 in requirements).
- Q1 `/mds-scan` placement · Q2 worktree naming · Q5 PR/MR auth · Q7 per-repo doc
  locations · Q8 contribution command name.

Full list: `.memory/main-features-requirements.md` → Open questions.

## Where things live

- `.memory/implementation-plan.md` — living checklist (phases, merge gate).
- `.memory/main-features-requirements.md` — requirements, decisions, open questions, jargon.
- `docs/design/prd/mds-harness-core.md` — PRD.
- `docs/design/adr/` — ADRs.
- `config.example.yaml` — team config schema.

## Content rule

All shipped content must be MDS-original — no references to any third-party or source
project, its org, or its internal names/files, in any tracked file (docs, memory, code,
templates). Sweep before every commit/push:

```sh
grep -rain '<forbidden-source-terms>' . --exclude-dir=.git
```