# MDS Harness — requirements for main (merged as v1.0.0)

Captured: 2026-07-17, from conversation with Dariusz.
Status: Phases 0–7 implemented and merged to `main` (PR #1, 2026-12-14); released as **v1.0.0** (previous version archived as `v0.1.0`). Phase 8 core metrics capture is on `feat/per-task-metrics` (PR #5, open; not merged) — tokens only, per-ADE trigger capture; see §15.

## Main rules (govern everything)

1. > MDS Harness must bring quality and standards, but it cannot slow work down.

   Every flow, gate, and template is weighed against this. The fast track (§5) exists because of it.

2. Harness content must be easy to review:
   - Readable form: short sentences, bullet points.
   - Applies to skills, commands, templates, docs, and everything else we create.
   - Not too long when it doesn't need to be.

3. User documentation (`docs/`) must always be up to date — for agents and devs alike. When a feature changes, its docs change in the same effort. Do not document features that do not exist yet.

## 1. Install

- The install flow itself: bootstrap via `install.md`, `install/steps.yaml`, steps (clone → retarget → ADEs → setup → verify → complete). Scaffolded on `feat/mds-install-flow`.
- Must be complete and tested end-to-end before merge, and must include the scan/detection below (§5).

## 2. SDLC document templates

Templates for the document types needed across the SDLC. Live in mds-harness (`templates/`) and are OVERWRITTEN on `/mds-update` — the harness is the source of truth. Personalization must survive updates → see §6.

### Core set (confirmed)

- **PRD** — Product Requirements Document.
- **PDR** — Product Decision Record. MDS-original. Records product / scope / roadmap / architecture-adjacent decisions.
  - Fields: who decided, why, impact, risks addressed, new risks introduced.
  - Feeds into: PRD, ADR, implementation plan.
  - Meeting-notes link: mark the decision in the meeting note; if the impact is not small, write a separate PDR and link it from the meeting note.
  - Structure: a decision-record layout (status / owner / decided-by / context / decision / options / consequences), extended with the impact + risks fields.
- **ADR** — Architecture Decision Record.
- **Task definition** — a task-workspace template.
- **Implementation plan**.

### Approved additions (2026-07-17)

- Meeting notes (`meeting-notes.md`) — tied to PDR above.
- User stories (`user-stories.md`) — PRDs reference them.

### Optional candidates (not approved; revisit if needed)

- Work item (`work-item.md`) — broader task tracking
- Codebase / project analysis (`codebase-analysis.md`, `project-analysis.md`)
- Research note (`research-note.md`)
- Intake issue / requirements intake (`intake-issue.md`)

### Template style

- Style: concise sections, tables for structured fields, `{{placeholder}}` markers.
- Must satisfy main rule #2 (readable, short, bullets, easy to review, not too long).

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
  - Commit / PR-title convention: **Conventional Commits** — resolved 2026-07-17, see §12.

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

## 8. User documentation (`docs/`)

- Start user docs in a `docs/` dir at the repo root: how to install, how to customize, and so on. Audience: mds-harness users (devs + agents).
- Rule: always up to date (main rule #3). Document only what exists.
- Proposed initial structure (only what exists today):
  - `docs/installation.md` — bootstrap via `install.md`, the steps, the retarget model.
  - `docs/commands.md` — `/mds-update`, `/mds-sync`, `/mds-config`.
  - `docs/configuration.md` — `config.yaml` (harness + repositories), `.mds-user-config.yaml` (ADE selection).
  - `docs/workspace-layout.md` — project-root layout, `.mds-harness/`, links.
- Add `docs/customization.md`, `docs/templates.md`, `docs/flows.md` as those features are implemented.
- Note: the "keep docs up to date" rule should also go into the shipped `.agents/AGENTS.md` once finalized.

## 9. Self-improvement functionality

- During sessions/implementation an agent may notice a gap in an installed skill.
- Flow:
  1. Copy the skill into `customizations/selfimprovements/` (staging area). Never edit the harness file in place.
  2. Improve the copy there.
  3. Show the user the improvement and ask.
  4. User options:
     - **Promote** — move it into the project-wide customization dir; installation applies it via the hierarchy (overrides the harness default). Committed to the team harness repo → shared with the team.
     - **Contribute upstream** — PR/MR to the source repository suggesting the improved general skill (uses the §7 contribution tool).
     - **Discard**.
- Prevention rule: harness files are never edited in place. Improvements live in the customization layer. This keeps `/mds-update` clean.

### Update priority (proposed — awaiting approval)

Scenario: a self-improved skill exists in the team harness repo; a new upstream release also ships its own version.

- Runtime priority is unchanged: repo-specific > project customization > harness default. The customized (improved) skill wins at runtime.
- The mechanism is the manifest (§10): the harness copy of the skill is a managed path → replaced by the release; the self-improved copy lives in excluded `customizations/` → preserved. Managed and excluded are disjoint → no file-level conflict.
- The update report still flags every customization that overlaps a file the new release changed → keep / retire / rework. If the team's upstream PR was merged, the customization is redundant → suggest retiring it.

## 10. Update mechanism (manifest model)

MDS uses a manifest-driven update: `update-manifest.yaml` + a staged copy — NOT a git merge. This is the "adjustment to mds-harness setup".

- **Manifest** (`update-manifest.yaml` at the mds-harness root) — the overwrite allowlist:
  - `managed_paths` — harness content the update replaces: `.agents/`, `install/`, `docs/`, `templates/`, `README.md`, `config.example.yaml`, `LICENSE`, `install.md`, … Directory entries mirror wholesale.
  - `excluded_paths` — team data, never touched: `config.yaml`, `customizations/`, `repos-data/`, `.versions/`, `.backup/`. Anything not listed is also preserved.
- **Flow**:
  1. Keep the team `main` clean and in sync with `origin/main`; read `source_repository` + `version` from config (never infer from `origin`).
  2. Stage the target release into `.mds-harness/.versions/<version>` (clone the tag; validate the manifest).
  3. Back up every existing managed path into `.mds-harness/.backup/<version>/<timestamp>/` (ignored, never committed).
  4. Replace managed paths from the staged release; update only `harness.version` in config.
  5. **Re-run the mds-harness setup** — this is the "adjustment to setup": re-apply the hierarchy (copy customizations into each ADE read dir) and reconcile links.
  6. Verify managed paths match the release; excluded paths and remotes unchanged.
  7. Commit on a branch (`chore(mds-harness): update to <version>`), ask the user to open a PR/MR, wait for merge confirmation, then fast-forward `main`.
- **Why not git merge:** the manifest keeps managed (replace) and excluded (preserve) disjoint, so team data is never at risk and there are no data-file merge conflicts. The release lands through a reviewed PR, like any other team change.
- **Self-improvement tie-in:** improved skills live in excluded `customizations/` → survive updates; the hierarchy makes them win at runtime (§9).

### Tooling (avoid token burn)

- The mechanical parts of an update must be a tool, not agent steps — deterministic work should not burn tokens.
- Split of labor:
  - **Tool (deterministic):** validate the manifest (relative paths, no `..`, no symlink escape, no managed/excluded overlap, managed_files present), stage the release, back up managed paths, replace from the staged release, bump `harness.version`, verify (managed match the release; excluded + remotes unchanged). Emits a structured report.
  - **Agent (judgment):** read config + git state, get user approval, handle conflicts/edge cases, commit + PR/MR, talk to the user.
- Proposed commands: `plan --version <v>` (validate + dry-run report, `--json`) and `apply --version <v> --backup <dir>` (stage + backup + replace + bump + verify).
- Location in the repo: `.agents/tools/update/` (installed to `.mds-harness/.agents/tools/`).
- Runtime: **Python** — decided 2026-07-17, recorded in ADR `docs/design/adr/0001-python-for-tools.md`. Chosen for readability, runs-from-a-clone (no build/CI), and contribution-friendliness (devs improve tools in place + contribute via PR). Node is the fallback (only if the team is JS-native); Go/Rust rejected (compiled binaries need rebuilds + a binary-distribution pipeline); sh+PowerShell rejected (dual maintenance + fragile logic).

## 11. Design docs location (`docs/design/`)

- mds-harness's own product/architecture records (PRD, PDR, ADR, architecture) live in `docs/design/`, with subfolders `adr/`, `prd/`, `pdr/`, `architecture/`.
- Maintainer-only: never linked into user context (`AGENTS.md` does not point here), so installed projects do not carry it as context.
- User-facing docs stay in `docs/` (linked); design docs stay in `docs/design/` (unlinked).
- First ADR written: `docs/design/adr/0001-python-for-tools.md` (tool language = Python).

## 12. Commit convention + changelog

- **Convention: Conventional Commits** `type(scope): subject` — resolves Q6 (commit / PR-title convention). PR/MR titles follow it too.
- Rule: every commit must allow generating a proper **changelog** and a **list of new/changed functionality** from the commit messages.
- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `build`, `ci`, `chore`, `perf`. `feat`/`fix` drive the changelog Features/Fixes sections; `docs`/`chore` are bookkeeping.
- Ships as a **rule** in `.agents/AGENTS.md` (working rules) so every installed project follows it. It is an always-on policy, so a rule fits better than an on-demand skill.
- **Changelog** = `/mds-changelog` **command** + a deterministic Python **tool** (ADR 0001) that parses conventional commits + a **skill** that formats/groups the output. Mechanical parsing = tool (token efficiency); the skill shapes presentation.
- **Groups (built 2026-07-17):** Breaking Changes (`!` / BREAKING CHANGE, pinned first), Features (`feat`), Bug Fixes (`fix`), Maintenance (`build`/`ci`/`chore`/`perf`), Documentation (`docs`), Other (unmapped). "Ops" renamed **Maintenance**; optional split of `perf` into **Performance**. The type→section map is the tool's `GROUPS` (configurable, one place).
- **Built:** tool `.agents/tools/changelog/mds_changelog.py` (Markdown/JSON; `--from`/`--to`/`--limit`), command `.agents/commands/mds-changelog.md`, skill `.agents/skills/changelog-format/SKILL.md` (command loads it by path). Verified against this repo's history. Note: `.agents/skills/` is not yet ADE-wired (the command references it directly); wiring skills into install is a follow-up.

## 13. One team harness repo for many projects

Goal: a team works on several projects with ONE team harness repo, not one per project (N repos to maintain). The many-repos option stays valid, but one-harness-for-many-projects should be first-class.

Decisions (2026-07-17) — encoded into `config.example.yaml` after confirm:

- **Topology:** one workspace holds several projects. Workspace root = `.mds-harness/` + repositories; `projects` groups them. Repositories live at their `directory` path, which **may include subfolders** (e.g. `backend/api`) to group them — keeps the root clean with many repos or several projects served from one harness repo. (Subfolder support added 2026-12-13; `directory` is a path, backward-compatible with a plain folder name.)
- **Cardinality: many-to-many.** A project holds many repos (be / fe / iac / … — can be hundreds). A repo can belong to several projects (e.g. an argo-config repo). Each repo lists its projects (`projects: [ids]`); project→repos is derived by filtering.
- **Docs location (first iteration):** point to a repo that is in the config + a specific path in it — `docs.repository` (a repo `common_name`) + `docs.path`. Per-doc-type refinement later.
- **Shared config:** `config.yaml` stays shared/committed (one team repo); directories standardized in it.

```yaml
projects:
  - id: backend
    name: Backend API
    description: Core API services and shared libraries.
    docs:
      repository: api      # common_name of a repo in `repositories`
      path: docs/          # path within that repo
repositories:
  - url: git@github.com:Team/api.git
    common_name: api
    directory: api
    default_branch: main
    platform: github
    projects: [backend]    # projects this repo belongs to (can be several)
```

## 14. User identity + task tracking (`/mds-my-current-tasks`)

- **User identity at install:** capture the user in `.mds-user-config.yaml` (personal, never committed): name + git identity (email) + optional handle. This is the "me" that task queries match against.
- **Tasks attach to users:** each task records its `owner`; the user can later see what they were working on.
- **Recognizing in-progress tasks (work is on branches):** a task is a branch; the branch carries its task definition, memory, and implementation plan. The task definition holds structured metadata — `id`, `title`, `status` (todo / in-progress / blocked / done), `owner`, `branch`, links. To find in-progress tasks: enumerate branches, read each branch's task definition, filter by status (and by owner for "my" tasks).
- **Command:** `/mds-my-current-tasks` — the current user's tasks in progress (optionally recently completed).
- **Resolved (2026-12-13):** planning artifacts live in the **team harness repo** (a dedicated top-level area, e.g. `sdlc/`), organized per project. The team harness repo is the "planning brain": implementation plans, task definitions, epic analysis, spike findings, and skip/decision records all persist there on `main`. **Code never goes there** — code stays in the project repos' worktrees/branches; the task definition's `branch` field links out to it. This also simplifies discovery: `/mds-my-current-tasks` reads the artifacts area (filter by `owner` + `status`), no branch enumeration.
- **Reconciled with "protected, stays on main":** the protection is about keeping *code/work* out of the harness. The artifacts area is team data — a normal writable area, exempt from `/mds-update` managed paths (Phase 6 manifest `excluded_paths`).
- **Resolved (2026-12-13) — artifact flow to `main`:** **always PR/MR + merge.** Every change to the `sdlc/` area (plans, task defs, status flips, skip/decision notes) goes through a branch in the harness repo → PR/MR → merge. Uniform + fully reviewed; the coordinator automates the mechanics (branch name, PR/MR via `gh`/`glab`, description from template) so it stays fast. Consequence: task execution touches two repos — code PR/MR in the code repo + record PR/MR in the harness repo.
- **Resolved (2026-12-14):** artifacts folder = `sdlc/<project-id>/{epics,tasks,spikes}/<ticket>-<slug>/` (built in Phase 4a). User-config identity → task `owner`: **name and surname** — `developer.name` in `.mds-user-config.yaml`, captured at install by the `capture-identity` step (detected from git, confirmed or corrected, optional handle, skippable); `/mds-resume-work` matches `owner` against it. **Email rejected as owner key (2026-12-14): multiple emails can be attached to one account — the git email is kept in the config as the commit identity only.**

## 15. Metrics + usage tracking (Phase 8)

**Current status (2026-12-30):** the core is implemented on PR #5, which is open
and not merged. Fixture tests and a GitHub Actions workflow are on the branch;
live ADE stores are not used by CI. The review-fix revision addresses the
reproduced PR #5 findings and passes 151 metrics + 19 customization fixture
tests; fresh focused reviews passed with no remaining findings. Live
attribution checks remain open.

Per-task LLM usage capture. Decisions (2026-12-17/18):

- **Tokens only — no price table.** Cost computation was skipped by developer
  decision; `metrics.jsonl` records tokens, model, provider, agent, task,
  session, message, ts (+ optional reasoning / duration / TTFT / status).
  Derive costs downstream if needed.
- **Hook triggers, no daemon.** Thin per-ADE triggers (opencode plugin, omp
  extension, claude-code `Stop` hook) invoke one shared Python tool
  (`.agents/tools/metrics/mds_metrics.py`) that reads each ADE's native usage
  store (read-only) and appends to the task's committed `metrics.jsonl`.
  Triggers re-check the tool path per event — no restart needed after merge.
- **Verification:** fixture tests cover reader attribution, deduplication and
  reconciliation, task-scoped state, partial lines, same-inode rewrites,
  database replacement, escaped SQLite URIs, corrupt-store failures, strict
  metrics reads, finite tokens, Cursor estimates and stale-state recurrence
  recovery, latest/peak reporting, VS Code write-ahead and partial-write
  recovery, concurrent flushing, rendering, summary, rollup, doctor legacy
  discovery, and trigger materialization. Customization tests cover
  symlink-safe destinations, shell quoting, exact per-workspace hooks, strict
  verification, settings conflicts, and safe deselection. Live ADE stores are
  not used by CI, and live task attribution remains unverified for copilot-cli,
  grok, Cursor, and VS Code Insiders.
- **Per task dir.** `metrics.jsonl` (append-only; JSONL not `.json` —
  crash-safe + concurrent-ADE-safe) + rendered `metrics.md`, committed in the
  task's `sdlc/` dir. Attribution via the worktree convention
  `.worktrees/<project>/<task>/<repo>`; sessions outside task worktrees are
  not captured.
- **ADE coverage:** opencode = location-aware event flush; omp = user-level
  extension with task-scoped throttling and unthrottled turn end;
  claude-code = per-turn `Stop` hook; copilot-cli =
  per-request SQLite reader (fixture-tested); grok TUI and headless = per-turn
  `turn_completed` reader (fixture-tested); cursor = **estimated** via
  context-window occupancy (`contextTokensUsed` — input/prompt side,
  cumulative; no per-message tokens; ADR 0002); VS Code Insiders Copilot Chat
  = native-group reader with exact same-source accounting records, at most one
  per group, plus write-ahead crash recovery (ADR 0005); stable VS Code = gap
  because its extension API/OTel path is not wired. Gaps +
  limits are reported in `docs/metrics.md`.
- **PRD:** the "hook configs by default" exclusion now blesses per-ADE
  metrics-capture triggers as the one exception.

## Jargon

- **Team harness repo** (team repo): the team's own copy of mds-harness. `.mds-harness` `origin` points here. Seeded from a pinned release at install; carries team data (`config.yaml`, customizations, `repos-data/`). Updates merge new upstream releases into its `main`.
- **Source repository** (upstream): the canonical mds-harness repo (`git@github.com:DevNotes-it/mds-harness.git`). Releases come from here; contributions (PR/MR) target here. Never pushed to directly from installs.
- **Self-improvement**: an agent-proposed fix/improvement to an installed skill, staged in `customizations/selfimprovements/` before any promotion (§9).

## Open questions

1. ~~`/mds-scan`: separate command/step vs detection folded into install + `/mds-sync`?~~ Resolved (2026-12-13): fold platform detection into install + `/mds-sync`; no separate `/mds-scan`. Ask + store `platform` per repo; auto-detect only as a suggestion.
2. ~~Ticket worktree dir: exact naming format for "ticket number + slug"?~~ Resolved (2026-12-13): `.worktrees/<ticket>-<slug>/` — tracker id normalized to lowercase kebab + lowercase kebab slug joined by `-` (e.g. `.worktrees/mds-42-add-changelog/`); branch name mirrors it.
3. ~~Customization precedence order (repo-specific vs project-wide vs harness default)?~~ Resolved (2026-12-14): **repo-specific > project customization > harness default** (most specific wins). A customization replaces the harness default at the same relative path; layers are disjoint at file level (customizations in excluded paths, defaults in managed paths). Recorded in `customizations/README.md` + `docs/design/architecture/customization-and-update.md`.
4. ~~Document types~~ Resolved (2026-07-17): approved set = PRD, PDR, ADR, task definition, implementation plan + meeting notes + user stories. Work item / analysis / research / intake stay optional.
5. ~~PR/MR tooling + auth model for the agent~~ Resolved (2026-12-13): `gh` (GitHub) / `glab` (GitLab) CLIs using the developer's existing login; harness stores no tokens; per-repo `platform` picks the CLI.
6. ~~Convention for commits and PR/MR titles~~ Resolved (2026-07-17): Conventional Commits — see §12.
7. ~~Where per-repo documentation locations live (§4) — config.yaml schema addition?~~ Resolved (2026-12-14): **`config.yaml`, a per-repo `docs` block** mapping ADR / PRD / PDR / architecture / architecture-revisions to a path (optional `repository` override → another registered repo). No global assumption — an unset location is "unknown"; the Coordinator discovers it on first use (scan the repo → suggest → confirm → record, propose→approve→write). Built: `config.example.yaml`, `docs/configuration.md`, flows gates note, coordinator "Documentation locations", `/mds-config` option.
8. ~~Contribution tool command name (§7)~~ Resolved (2026-12-14): **`/mds-contribute`** — fork-based PR/MR to `harness.source_repository` via the developer's `gh` / `glab` login. Built in Phase 7 (`.agents/commands/mds-contribute.md` + `templates/contribution.md`); serves the self-improvement "contribute upstream" path.
16. ~~Project definition + repo selection (§13)~~ Resolved (Phase 4): `/mds-project-create` + `/mds-project-edit` manage the `projects` list (propose→approve→write, offer-commit/never-push); `/mds-config` edits repositories. Built.
9. ~~Update mechanism (§10)~~ Approved (2026-07-17): manifest model confirmed (managed/excluded + staged copy + backup + re-run setup + PR).
10. ~~Update tool runtime (§10 Tooling)~~ Decided (2026-07-17): **Python** for all mds-harness tools (ADR `docs/design/adr/0001-python-for-tools.md`).
11. ~~Multi-project workspace topology (§13)~~ Resolved (2026-07-17): one workspace holds several projects.
12. ~~Repo→project cardinality (§13)~~ Resolved (2026-07-17): many-to-many — each repo lists `projects: [ids]`.
13. ~~Shared config vs local dirs (§13)~~ Resolved (2026-07-17): shared config; `directory` standardized in `config.yaml`.
14. ~~Changelog exposure (§12)~~ Resolved (2026-07-17): `/mds-changelog` command + Python tool + formatting skill.
15. ~~Changelog "ops" group (§12)~~ Resolved (2026-07-17): renamed **Maintenance** (build/ci/chore/perf); added Documentation + Breaking Changes groups. Built — see §12.

## Notes

- This file is temporary working memory, tracked in git at `.mds-harness/.memory/`. Not shipped content yet. When mds-harness gets a proper memory approach, it moves there — or is removed if unneeded.
- Actionable next steps live in `implementation-plan.md` (same folder) — a living checklist aligned with these requirements.
- **Content rule:** all shipped content must be MDS-original — no references to any third-party or source project, its org, or its internal names/files, in any tracked file (docs, memory, code, templates). Sweep for this before every commit/push.
- Current repo state (2026-12-30): `main` is canonical; Phases 0–7 shipped as v1.0.0 (`bb9452f`). Phase 8 core is on `feat/per-task-metrics` (PR #5, open; not merged), with fixture tests and CI added. Tags: `v0.1.0` (pre-work archive), `v1.0.0` (release). The PR #5 review-fix revision is implemented with 151 metrics + 19 customization tests; fresh focused reviews passed with no remaining findings. Live attribution checks and stable/Windows VS Code verification stay in this branch's backlog.
