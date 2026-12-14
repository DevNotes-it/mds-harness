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

- Install flow + commands: `install.md`, steps (clone → retarget → ADEs → setup →
  verify), `/mds-update`, `/mds-sync`, `/mds-config`. Install is resumable +
  mode-aware (first / configured / resumed); dry-run verified.
- Project management: `/mds-project-create`, `/mds-project-edit`; identity capture
  (`.mds-user-config.yaml` `developer`); task `owner` = name + surname.
- Per-repo doc definitions: `config.yaml` per-repo `docs` block; Coordinator
  discovers an unset location on first use (scan → suggest → confirm → record).
- SDLC: flows in `docs/flows/` + `sdlc-flows` skill; 9 role agents; memory
  contract; `/mds-start-work` / `/mds-resume-work` / `/mds-close-work`.
- Multi-project config: `projects` + repo→projects mapping; one team harness repo
  serves many projects (a repo can belong to several).
- Changelog: `/mds-changelog` command + Python tool + `changelog-format` skill.
- Customization system (Phase 6): `update-manifest.yaml` + `customizations/` +
  `repos-data/`; `self-improvement` skill; update tool (`plan` / `conflicts` /
  `apply`); `mds_customize.py` materializes the effective set (copy-at-install,
  replaces the link model); `docs/customization.md` + `docs/templates.md`.
- Contribution tool (Phase 7): `/mds-contribute` command (fork-based PR/MR to
  `harness.source_repository`) + `templates/contribution.md`.
- Commit convention: Conventional Commits rule shipped in `AGENTS.md`.
- `docs/design/`: structure + ADR 0001 (Python for tools) + core PRD.
- GitHub ruleset template (`templates/github-rulesets/`).

## Next steps

1. Phase 7 wrap-up: contribution command + template + docs (this pass), then the
   merge gate.
2. **Merge gate:** Phases 1–7 done AND an install dry-run passes. Then merge
   `feat/mds-install-flow` → `main` and push.
3. Phase 8 (metrics + cost tracking) is post-merge, NOT a merge-gate blocker.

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

None blocking. All numbered questions (Q1–Q16) are resolved — see
`.memory/main-features-requirements.md` → Open questions. Task-artifact location
resolved (2026-12-13): planning artifacts live in the team harness repo under
`sdlc/<project-id>/…`; code never goes there. Q8 resolved (2026-12-14):
`/mds-contribute`.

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