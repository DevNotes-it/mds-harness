# MDS Harness — implementation plan

Living checklist. Ordered by dependency; check items off as they complete.
Requirements + rationale: `main-features-requirements.md` (same folder).

**Merge gate:** `feat/mds-install-flow` → `main` only after Phases 1–7 are done and the install dry-run passes.

Status legend: `[ ]` todo · `[~]` in progress · `[x]` done

---

## Commit convention (applies to every commit)

Use **Conventional Commits** `type(scope): subject` so a changelog and a
list of new/changed functionality can be generated from the messages.
Types: `feat`, `fix`, `docs`, `refactor`, `test`, `build`, `ci`, `chore`, `perf`.
`feat`/`fix` drive the changelog Features/Fixes sections; `chore`/`docs` are
bookkeeping. Sweep for forbidden references before every commit/push.

## Phase 0 — Housekeeping (done)

- [x] Commit `templates/github-rulesets/` (ruleset JSON + README). — `b306726`
- [x] Push branch `feat/mds-install-flow` (ruleset + `docs/design/` + memory). — pushed through `c2d5e6e`
- [ ] (User, on GitHub — optional, independent) Import `protect-main-prs-only.json` ruleset.

## Phase 1 — SDLC document templates (approved — start here)

Location: `templates/documents/`. Style: concise sections, tables for structured fields, `{{placeholders}}`, honoring main rule #2 (readable, short, bullets, not too long).

> Built + verified: all 7 templates + `README.md` under `templates/documents/`. Content sweep clean, `{{placeholders}}` consistent.

- [~] PRD.
- [~] PDR — MDS-specific. Fields: who decided, why, impact, risks addressed, new risks introduced. Links to affected PRD / ADR / implementation plan. States the meeting-notes link rule.
- [~] ADR.
- [~] Task definition — must carry metadata: `id`, `title`, `status` (todo/in-progress/blocked/done), `owner`, `branch`, links — so tasks are attributable and discoverable (`/mds-my-current-tasks`, §14).
- [~] Implementation plan.
- [~] Meeting notes. Include the PDR link rule (small decisions stay inline; non-small impact → separate PDR, linked from the note).
- [~] User stories.

Approved additions (2026-07-17): meeting notes + user stories. Optional, not approved (revisit if needed): work item, codebase/project analysis, research note, intake issue.

## Phase 2 — User documentation (`docs/`)

Rule: always up to date (main rule #3). Document only what exists.

> Done: user docs created (`docs/README.md` + installation / commands / configuration /
> workspace-layout), `/mds-changelog` added to the README command list, and the
> "keep docs current" rule added to `.agents/AGENTS.md`. Documented only what
> exists; identity capture (Phase 4) and the "later" docs deferred.

- [x] `docs/installation.md` — bootstrap via `install.md`, the steps, the retarget model.
- [x] `docs/commands.md` — `/mds-update`, `/mds-sync`, `/mds-config`, `/mds-changelog`.
- [x] `docs/configuration.md` — `config.yaml` (harness + repositories), `.mds-user-config.yaml` (ADE selection).
- [x] `docs/workspace-layout.md` — project-root layout, `.mds-harness/`, links.
- [x] Add the "keep docs up to date" rule to the shipped `.agents/AGENTS.md`.
- [ ] Later, as features land: `docs/customization.md`, `docs/templates.md`, `docs/flows.md`.

## Phase 3 — Install dry-run (validate the foundation)

Can be pulled forward at any time — it validates the existing flow, not new work.

- [ ] Simulate a full install in a mock project using a local bare repo as the stand-in team repo.
- [ ] Exercise: clone-release → retarget-repository → choose-ades → default-setup → verify → complete.
- [ ] Confirm idempotent rerun + conflict handling (nothing overwritten).
- [ ] Fix whatever breaks.

## Phase 4 — Gates + flows + fast track

Resolve first: Q1 (`/mds-scan` placement), Q2 (worktree naming), Q5 (PR/MR tooling + auth), Q6 (commit / PR-title convention).

- [ ] Define gates: when each document type (PRD / PDR / ADR / task definition / implementation plan) must be created.
- [ ] Define flows: how work moves through the SDLC.
- [ ] Define fast track: small changes / fixes; always worktree `.worktrees/<ticket>-<slug>`; draft PR/MR auto-created on origin; description updated during planning + implementation.
- [ ] Platform recognition (github vs gitlab): ask the developer + store in config; auto-detect as a suggestion only (no domain guessing).
- [ ] PR/MR description template + commit / PR-title convention.
- [ ] Task tracking (§14): capture user identity at install → `.mds-user-config.yaml` (name + git identity).
- [ ] `/mds-my-current-tasks` command + branch-based task discovery: a task is a branch carrying its task definition/memory/plan; enumerate branches, read the task definition (status/owner), filter by status + owner. (Task-artifact location open — see §14.)

## Phase 5 — Per-repo documentation definitions

Resolve Q7.

- [ ] Config schema: where each repo's docs live — ADR, PRD, PDR, architecture, architecture revisions. Brownfield-aware, per repo (no global assumption).

## Phase 6 — Customization system

Resolve Q3.

- [ ] (Foundational) Rebuild `/mds-update` on the manifest model (§10): add `update-manifest.yaml` (managed_paths / excluded_paths), stage the release in `.versions/`, back up + replace managed paths, then re-run setup. Never a raw `checkout` of the tag.
- [ ] Build the update tool (§10 Tooling): deterministic `plan` + `apply` (validate manifest, stage, backup, replace, bump version, verify) so the agent does not burn tokens on mechanics. Language: Python (ADR `docs/design/adr/0001-python-for-tools.md`).
- [ ] `repos-data/` area (audit data + repo-specific templates).
- [ ] Project-wide customization dir (templates, agents, skills).
- [ ] Self-improvement flow (§9): `customizations/selfimprovements/` staging → promote to project customization / contribute upstream / discard; never edit harness files in place.
- [ ] Copy-at-install into each ADE's read dir (avoid startup context overload).
- [ ] Precedence: repo-specific vs project-wide vs harness default.
- [ ] Wire `.agents/skills/` into install (default-setup + verify) — install links only `commands/` today. Copy skills into each ADE's read dir with the precedence above. Triggered by the changelog skill at `.agents/skills/changelog-format/`.
- [ ] Installation report: which originals were overwritten.
- [ ] Update conflict handling: report customizations overlapping files the new release changed (keep / retire / rework; retire when upstream adopted the team's contribution).
- [ ] `docs/customization.md` + `docs/templates.md`.

## Phase 7 — Contribution tool

Resolve Q8.

- [ ] Command (`/mds-propose` or similar): fork-based PR/MR to `harness.source_repository`, contributor's own credentials (`gh` / `glab`).
- [ ] Suggestion / PR description template.
- [ ] Serves the self-improvement "contribute upstream" path (§9).
- [ ] `docs/` page for it.

## Merge gate

- [ ] Phases 1–7 complete (at minimum: templates, gates, flows + fast track, doc definitions, customization + self-improvement, contribution tool).
- [ ] Install dry-run passes.
- [ ] `docs/` up to date.
- [ ] Then merge `feat/mds-install-flow` → `main`.
