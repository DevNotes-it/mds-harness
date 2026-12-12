# MDS Harness — requirements for main (pre-merge)

Captured: 2026-07-17, from conversation with Dariusz.
Status: working notes — NOT implemented yet.
Merge gate: `feat/mds-install-flow` (pushed, unmerged) will NOT be merged to `main` until the functionality below exists.

## Main rules (govern everything)

1. > MDS Harness must bring quality and standards, but it cannot slow work down.

   Every flow, gate, and template is weighed against this. The fast track (§5) exists because of it.

2. Harness content must be easy to review:
   - Readable form: short sentences, bullet points.
   - Applies to skills, commands, templates, docs, and everything else we create.
   - Not too long when it doesn't need to be.

## 1. Install

- The install flow itself: bootstrap via `install.md`, `install/steps.yaml`, steps (clone → retarget → ADEs → setup → verify → complete). Scaffolded on `feat/mds-install-flow`.
- Must be complete and tested end-to-end before merge, and must include the scan/detection below (§5).

## 2. SDLC document templates

- Templates for the document types needed across the SDLC, at minimum:
  - PRD
  - PDR
  - ADR
  - Task definition
  - Implementation plan
  - (and others as discovered)
- Templates live in mds-harness and are OVERWRITTEN on `/mds-update` — the harness is the source of truth.
- Personalization must survive updates → see §6.

## 3. Gates

- General gates: WHEN each document type must be created (e.g. when an ADR, PRD, PDR is required).
- Gates are part of the flows (§5) and must respect the main rule — the fast track bypasses most gates for small changes/fixes.

## 4. Per-repo documentation definitions

- A definition of where documentation for each repo is stored.
- Should possibly also record WHERE these live: ADR, PRD, PDR, architecture, architecture revisions.
- Locations can differ per repo — especially for brownfield projects → per-repo configuration, no global assumption.
- Likely home: `.mds-harness/config.yaml` (team config) or the repos-data area (§6). Decide later.

## 5. Flows + fast track

### Flows

- Definitions of the different flows (how work moves through the SDLC) and how each should work.

### Fast track (small changes, fixes)

- Purpose: don't slow down small work. Still consistent, but lightweight.
- ALWAYS worktree-based, no exceptions:
  - Worktrees live in `.worktrees/` inside the main checkout of the repo.
  - Each worktree is a ticket subdirectory: ticket number + slug (exact naming convention TBD, e.g. `<ticket-number>-<slug>`).
- When a new worktree with a new branch is created, the harness must:
  - Prepare a draft PR/MR on origin automatically.
  - Keep the PR/MR description updated properly during planning and implementation.

### Platform access for PR/MR (GitHub + GitLab)

- Must define how the agent gets access to the repos to create/update PRs/MRs (auth model, tooling) — open design item.
- Both GitHub and GitLab must be supported; different tools/commands are needed per platform.
- The config file should record the platform per repo (github vs gitlab, possibly host), because different tooling/commands apply.
- Also needed:
  - A template for PR/MR descriptions.
  - A conventional approach to commit messages and PR/MR titles (TBD, e.g. Conventional Commits).

### Platform recognition (`/mds-scan`)

- Dariusz asked whether platform recognition can be automatic during installation (`/mds-scan`).
- Correction (Dariusz): host/domain-based detection is NOT reliable —
  - Self-hosted instances exist; a domain may contain only "git", or nothing recognizable.
- Workable approaches:
  - Ask the developer during install/scan and store the answer in config (simple, reliable).
  - Auto-detect as a SUGGESTION only: probe the host's API roots (GitHub REST vs GitLab API v4) or read the user's `gh` / `glab` configuration. Confirmation stays authoritative.
  - Run the check during installation for already-cloned repos, and when `/mds-sync` registers new repositories.
  - Store the confirmed result per repo in config (`platform: github|gitlab`, maybe `host`).
- Open decision: keep `/mds-scan` as its own command/step, or fold detection into install + `/mds-sync`.

## 6. Templates & customization (surviving updates)

Problem: harness templates are overwritten on `/mds-update`, but projects have their own template requirements.

Captured ideas (NOT decided):

- **Repo-specific data**: a `.mds-harness/repos-data/` subdir (which also holds audit data) could store templates/data for a specific repo.
- **Project-wide (global) customizations**: a customization dir in `.mds-harness` for templates, agents, skills, etc. that are project-wide but NOT repo-specific. (Naming confirmed by Dariusz: `.mds-harness`, not a separate `.mds`.)
- **Context-overload risk**: loading all customizations at startup overfills context. Proposed approach:
  - Keep customizations stored in the `.mds-harness` storage area.
  - During installation, COPY them into the directories each AI harness actually reads (opencode, claude-code, vscode, cursor, …).
  - Define a proper hierarchy (precedence) for what gets copied from where (harness default vs project customization vs repo-specific).
- **Installation report**: store in `.mds-harness` a report showing which original templates/skills/files were overwritten by customizations.

## 7. Contribution tool (improvements back to the original repo)

- A tool for mds-harness users to contribute back to the original repository:
  - Improvement suggestions and/or code changes, delivered as a PR/MR to `harness.source_repository`.
- Design notes:
  - Fork-based flow: contributor forks upstream, works on a branch, opens the PR/MR with their own account and credentials (`gh` / `glab`).
  - Needs to know the upstream platform (from config — see §5 recognition).
  - A template for suggestion/PR descriptions (what changes, why, impact).
  - Command name TBD (candidates: `/mds-propose`, `/mds-contribute`).

### GitHub setup: open for PRs, closed for direct pushes (free account)

- mds-harness is a public repo, so the free plan is enough:
  - Settings → Branches → branch protection rule (or ruleset) targeting `main`.
  - Enable "Require a pull request before merging" (optionally require approvals).
  - Disable bypass (no actors allowed to bypass) — blocks direct pushes, including admins.
  - Merging stays possible only for users with write access (the owner); do not add contributors as collaborators — they can only fork + PR.
- Caveat: on the free plan, branch protection is available for public repos. If the repo ever becomes private, check plan limits.
- GitLab equivalent (for gitlab.com / self-hosted): protected branches — set "Allowed to push" / "Allowed to merge" so direct pushes stay off and merges go through MRs.

## Open questions

1. `/mds-scan`: separate command/step vs detection folded into install + `/mds-sync`? (see §5)
2. Ticket worktree dir: exact naming format for "ticket number + slug"?
3. Customization precedence order (repo-specific vs project-wide vs harness default)?
4. Full document-type list beyond PRD, PDR, ADR, task definition, implementation plan?
5. PR/MR tooling + auth model for the agent (`gh`/`glab` CLIs? tokens? per-platform config fields?)
6. Convention for commits and PR/MR titles (Conventional Commits?).
7. Where per-repo documentation locations live (§4) — config.yaml schema addition?
8. Contribution tool command name (§7) — `/mds-propose`, `/mds-contribute`, other?

## Notes

- This file is temporary working memory, tracked in git at `.mds-harness/.memory/`. Not shipped content yet. When mds-harness gets a proper memory approach, it moves there — or is removed if unneeded.
- Current repo state: branch `feat/mds-install-flow` pushed to origin (commit `91e850d`), `main` untouched, nothing merged.
