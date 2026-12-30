# Continuity — resuming MDS Harness work

Handoff snapshot for continuing MDS Harness work on another instance or session.
It captures the current state and next steps. The living checklist stays in
`.memory/`; this doc points to it.

**Branch:** `main` is canonical. Phases 0–7 shipped as **v1.0.0** (merged via PR #1,
merge commit `bb9452f`; previous version archived as `v0.1.0`). Phase 8 core
metrics capture is on `feat/per-task-metrics` (PR #5, open; not merged) — tokens
only, with no price table.

## How to resume

1. Clone `git@github.com:DevNotes-it/mds-harness.git` and check out `main`.
2. Read this file, then `.memory/implementation-plan.md` (living checklist) and
   `.memory/main-features-requirements.md` (requirements + decisions + open questions).
3. Apply the content rule at the bottom before any commit/push.

## What is done (shipped in v1.0.0)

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

**Phase 8 status:** core per-task token capture via per-ADE triggers
(opencode, omp, claude-code) → shared tool → `metrics.jsonl` + rendered
`metrics.md` was merged through PR #5 as `8511570` and released as `v1.1.0`.
Tokens only; no price table. Fixture tests and GitHub Actions checks are on
`main`. The behavior-preserving module split is on
`refactor/metrics-module-split`, with 151 metrics + 19 customization tests
passing, pending review/merge.
See `.memory/implementation-plan.md` → Phase 8 and `docs/metrics.md`.

**Remaining backlog (resume pointers):**

- **Per-ADE agent-file generator (4a-gen)** — model/effort config + tiers;
  deferred until the flow proves out (`.memory/implementation-plan.md` → Phase 4).
- **Metrics follow-ups** — copilot-cli, grok TUI/headless, VS Code Insiders
  Copilot Chat, and Cursor estimate-only capture are implemented with fixture
  coverage, including late-attribution, stable-snapshot, latest/peak, cross-task
  ledger, concurrent flushes, partial writes, write-ahead crash recovery,
  missing-state reconstruction, full native reconciliation, strict read
  failures, and the PR #5 trigger-safety hardening. The `mds_metrics.py` file
  split is implemented on `refactor/metrics-module-split`; live task
  attribution remains a follow-up.
- **Worktree convention** — ADR 0004 and its task artifacts are being handled in
  separate `worktree-convention` PRs; do not mix them into PR #5.
- **`/mds-recap` command** — session recap (design questions in the backlog
  item).

Housekeeping done (2026-12-14): the merged feature branches were deleted
(local + remote); `main` is the only branch.

Full ordered checklist: `.memory/implementation-plan.md`.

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