# MDS Harness — implementation plan

Living checklist. Ordered by dependency; check items off as they complete.
Requirements + rationale: `main-features-requirements.md` (same folder).

**Merge gate: PASSED (2026-12-14).** Phases 1–7 done + install dry-run passed → merged `feat/mds-install-flow` → `main` via PR #1 (merge commit `bb9452f`). Tagged **v1.0.0**; previous version archived as **v0.1.0** (old `main` `b32bee5`).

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
- [x] `docs/customization.md` + `docs/templates.md` (built Phase 6 step 5); the flows doc lives in `docs/flows/` (README + fast-track / task / epic / spike-research / hotfix / memory).

## Phase 3 — Install dry-run (validate the foundation)

Can be pulled forward at any time — it validates the existing flow, not new work.

- [ ] Simulate a full install in a mock project using a local bare repo as the stand-in team repo.
- [ ] Exercise: clone-release → retarget-repository → choose-ades → default-setup → verify → complete.
- [ ] Confirm idempotent rerun + conflict handling (nothing overwritten).
- [ ] Fix whatever breaks.

## Phase 4 — Gates + flows + fast track

Resolved (2026-12-13): Q1 — fold platform detection into install + `/mds-sync` (no `/mds-scan`); Q2 — `.worktrees/<ticket>-<slug>/`, tracker id as-is (lowercase kebab); Q5 — `gh`/`glab` CLIs with the developer's existing login; Q6 — Conventional Commits.

Flow/type model (2026-12-13): flows = fast track · task · epic · spike/research · hotfix. Task **type** = metadata (`quick-fix`, `bug`, `feature`, `chore`, `refactor`, `docs`, **`devops`**); **flow chosen by size**, spike/hotfix override by nature. `bug` adds reproduce → isolate → regression-test. Coordinator = default agent; infers flow from description (asks 1–2 only if unclear); skips allowed but recorded in the task definition. Commands `/mds-start-work` · `/mds-resume-work` · `/mds-close-work`. Coordinator/flows built as **skills** (on-demand), not subagents — the coordinator is the default agent.

**Phase 4a — flows + agents + memory + commands + linking (built 2026-12-13):**

- [x] Define gates + flows → `docs/flows/` (README + fast-track / task / epic / spike-research / hotfix), source of truth; `sdlc-flows` skill is a thin router.
- [x] Analysis roles → 9 agent definitions in `.agents/agents/` (coordinator + business-analyst / architect / qa / devops / implementator / code-reviewer / security / researcher), MDS-original.
- [x] Agent model (hybrid) → coordinator runs passes, delegates review/heavy/overflow to subagents; token guard in coordinator + AGENTS.md. **Per-ADE agent-file generator = deferred (4a-gen, after the flow proves out).**
- [x] Fast track + hotfix → `docs/flows/`; worktree `.worktrees/<ticket>-<slug>`; draft PR/MR via `/mds-start-work`.
- [x] PR/MR description template → `templates/pr-description.md`.
- [x] Memory contract → `docs/flows/memory.md` + `templates/agent-memory.md` + `templates/handover.md`; memories colocated under each task/epic dir; one owner per file; scoped-read briefs; compact handoffs.
- [x] Commands → `/mds-start-work`, `/mds-resume-work`, `/mds-close-work` (thin, delegate to coordinator).
- [x] AGENTS.md → "Coordinator (default role)" + delegation policy.
- [x] Install linking → `.agents/agents` + `.agents/skills` added to `default-setup.md` + `verify.md`; dry-run verified (create / idempotent / conflict-preserve / verify-OK).
- [x] Artifact lifecycle + always-PR/MR flow → encoded in coordinator + commands.

**Phase 4b/remaining:**

- [ ] Platform recognition (github vs gitlab): ask the developer + store in config; auto-detect as a suggestion only (no domain guessing). Fold into install + `/mds-sync`.
- [ ] Task tracking (§14): capture user identity at install → `.mds-user-config.yaml` (name + git identity). Task discovery is folded into `/mds-resume-work` (lists in-progress tasks filtered by owner + status in `sdlc/`); no separate `/mds-my-current-tasks` unless the developer wants one.
- [ ] Per-ADE agent-file generator (model/effort config + tiers) — deferred.
- [ ] **Project management flow + resumable install** (confirmed 2026-12-14). Nothing currently defines `projects` or maps repos→projects. Design:
  - **`/mds-sync` (extend):** register cloned repos not in config (scan at any depth, respect subfolder `directory` paths); reconcile structure changes (config ↔ disk, e.g. reorganized dirs) on approval; ask each repo's **platform** (auto-detect = suggestion only, never silent-guess).
  - **New install step "Workspace setup"** (after verify): scan workspace → register repos → guided first projects → after each, ask *add next or stop*.
  - **`/mds-project-create`:** create a project + assign repos; suggest groupings from the existing subfolder structure.
  - **`/mds-project-edit`:** edit a project (add/remove repos, docs location, etc.).
  - **Resumable install:** every step idempotent + re-runnable; re-running `install.md` resumes. Progress inferred from real state (is `.mds-harness` cloned? origin retargeted? links set? config populated? projects configured?), not a fragile flag. Guided project setup reads `config.yaml` to continue cleanly.
  - **Subfolder support (2026-12-13):** `directory` is a path that may include subfolders (`backend/api`); encoded in `config.example.yaml` + `docs/workspace-layout.md` + requirements §13.
  - **Install modes (added 2026-12-14):** install must recognize **first install** (no config → full guided flow) vs **configured workspace** (a new dev cloned the already-configured team harness repo → skip clone+retarget, set up links, clone the configured repos to their `directory` paths, never re-guide projects) vs **partial/resumed** (detect state, resume at first incomplete point). State detected from real artifacts, never a flag.
  - **Build order:** 1) ✅ `/mds-sync` extension + platform recognition (commit `483e797`) → 2) ✅ Workspace-setup step + resumable install + install-mode detection (commits `22fab89`/`5192389`/`8be9624`; first-install detection keys on config/origin — `.mds-harness` exists with the original repo and the install changes its origin) → 3) ✅ `/mds-project-create` + `/mds-project-edit` (commit `69c2294`; follow the `/mds-config` propose→approve→write pattern + offer-commit/never-push) → 4) ✅ identity capture (§14) — `capture-identity` install step after choose-ades; `.mds-user-config.yaml` gains `developer: {name, email, handle}`; task `owner` = **name and surname** matched against `developer.name` (resolved §14 open question; email rejected as owner key 2026-12-14 — multiple emails per account; git email kept as commit identity only); `/mds-resume-work` matches owner against `developer.name`. **Project-management flow complete; Phase 4 remaining: none (4a-gen per-ADE agent generator stays deferred).**

## Phase 5 — Per-repo documentation definitions

Resolve Q7. ✅ Resolved (2026-12-14): **`config.yaml` per-repo `docs` block** (home = team config, not repos-data — repos-data stays for audit data + repo-specific templates, Phase 6).

- [x] Config schema: where each repo's docs live — ADR, PRD, PDR, architecture, architecture revisions. Brownfield-aware, per repo (no global assumption). Schema: `docs: {repository?, adr, prd, pdr, architecture, architecture_revisions}` — paths within the repo (or `repository` = another registered repo). Unset = unknown → Coordinator discovers on first use (scan → suggest → confirm → record). Wired: `config.example.yaml`, `docs/configuration.md`, flows gates note, coordinator "Documentation locations" section, `/mds-config` third option. Planning artifacts stay in `sdlc/` (different concern).

## Phase 6 — Customization system ✅ COMPLETE

Resolve Q3. ✅ Resolved (2026-12-14): precedence = **repo-specific > project customization > harness default** (most specific wins; layers disjoint at file level). Build order confirmed 1→5 step by step. **Addition:** the update tool must store current + previous version in config (`harness.version` / `harness.previous_version` / `harness.updated`).

- [x] **Step 1 — manifest + customization layout (built 2026-12-14, commit `459be30`…`d5db055`):** `update-manifest.yaml` (managed_paths / excluded_paths, disjoint; **`sdlc/` excluded — planning artifacts never overwritten**); `customizations/` + `customizations/selfimprovements/` + `repos-data/` with READMEs (precedence recorded); **`self-improvement` skill** = the flow's source of truth; `.gitignore` (`.versions/` + `.backup/`); architecture note `docs/design/architecture/customization-and-update.md`.
- [x] **Step 2 — update tool + `/mds-update` rebuild (built 2026-12-14):** `.agents/tools/update/mds_update.py` (stdlib only, no build step) — `plan` (validate + dry-run report, `--json`) + `apply` (stage → backup → replace → bump `harness.version`/`previous_version`/`updated` → verify). Manifest validation (relative paths, no `..`, no overlap, managed exist); comment-preserving config edit; team data + remotes verified untouched. `/mds-update` command rebuilt on the tool — **no raw `checkout`**; agent keeps judgment (resolve target, approval, conflicts, commit + PR/MR). Dry-run + full apply + downgrade + edge cases (nonexistent tag, overlap, empty manifest, path validation) all tested against a mock repo. Next: step 3 (copy-at-install + hierarchy).
- [x] `repos-data/` area (audit data + repo-specific templates) — step 1.
- [x] Project-wide customization dir (templates, agents, skills) — step 1 (`customizations/`).
- [x] Self-improvement flow (§9) — step 1 (`self-improvement` skill: staging → promote / contribute upstream / discard).
- [x] Precedence: repo-specific > project customization > harness default — Q3 + step 1.
- [x] **Step 3 — copy-at-install + hierarchy (built 2026-12-14, commits `ed8b23b`…`ce3a239`):** `.agents/tools/customize/mds_customize.py` (stdlib only) computes the **effective set** — project customization (`customizations/`) wins over harness default (`.mds-harness/.agents/`) at the same relative path — and **copies** it into the workspace `.agents/` (replaces the old link model). Wires each selected ADE to `.agents/` (claude/opencode → `../.agents/commands`; vscode/cursor per-command); links root `AGENTS.md` → `.agents/AGENTS.md`. **Scope decision:** repo-specific customizations (`repos-data/<repo>/`) stay a per-repo read-time overlay — a workspace holds many repos, so one global `.agents/` cannot encode per-repo differences. `--verify` mode re-checks materialization + links (setup + verify = one source of truth). Idempotent (reuses dirs it materialized), never deletes unmanaged files, refuses symlinked `.agents/`, reports overwrites + additions. `default-setup.md` + `verify.md` rebuilt on the tool; all docs moved off the link model. Tested: fresh/idempotent run, migration from symlinks, conflicts preserved (user file / regular file / symlinked `.agents`), verify failure modes (missing / wrong-target / content-drift). Next: step 4 (update conflict handling).
- [x] **Step 4 — update conflict handling (built 2026-12-14, commits `c1c7f93`…`6bfe564`):** update tool `conflicts --version <v>` stages the release, maps each `customizations/` file to its `.agents/` managed path, and classifies it **masked / adopted / orphaned / added_by_release / unchanged / new_file** with keep-retire-rework guidance. Read-only (reuses existing staging); `--json`. `/mds-update` runs it between `plan` and `apply`. Tested against a mock repo covering every classification + post-apply re-check.
- [x] **Step 5 — docs (built 2026-12-14, commit `72ae230`):** `docs/customization.md` (precedence, where customizations live, the materialized effective set, self-improvement, update conflict handling) + `docs/templates.md` (SDLC document / handover / GitHub ruleset templates); both indexed in `docs/README.md`. **Phase 6 complete.**

## Phase 7 — Contribution tool ✅ COMPLETE

Resolve Q8. ✅ Resolved (2026-12-14): **`/mds-contribute`**.

- [x] Command `.agents/commands/mds-contribute.md`: fork-based PR/MR to `harness.source_repository`, the contributor's own `gh` / `glab` login. Agent-driven (fork/branch/PR state varies); works in a scratch clone outside the project root; never pushes to the team repo or upstream directly; never modifies the installed `.mds-harness/`. Platform confirmed from the URL host, never guessed.
- [x] PR description template `templates/contribution.md` (Improvement / Changes / Why upstream / How to test / Credits).
- [x] Serves the self-improvement "contribute upstream" path — the `self-improvement` skill's outcome now runs `/mds-contribute`.
- [x] Docs: `docs/commands.md` section + README + `docs/README.md` index; `docs/design/continuity.md` refreshed to the current state.

## Phase 8 — Metrics + usage tracking (released)

**Status:** implemented on `feat/per-task-metrics`, merged through PR #5 as
`8511570`, and released as `v1.1.0`.
**Tokens only — the price table was skipped by developer decision (2026-12-17);
no cost computation.** Trigger capture (opencode, omp, claude-code) and
on-demand native readers (copilot-cli, grok TUI/headless, VS Code Insiders,
Cursor estimates) → shared Python tool → per-task `metrics.jsonl` + rendered
`metrics.md` + compact
`summary`. The 2026-12-30 review-fix revision addresses the reproduced PR #5
findings and passes 151 metrics + 19 customization fixture tests; fresh
focused reviews passed with no remaining findings. Live task attribution
remains a verification follow-up for the on-demand readers.

**The 2026-12-14 deferral is superseded.** Its grounding analysis was resolved
by the current design:

1. *"The PRD excludes hooks by default"* → the PRD now blesses per-ADE
   metrics-capture triggers as the one exception (Phase 8).
2. *"The harness does not own the LLM calls / no universal tap"* → correct, so
   there is **no** universal tap: each trigger reads its own ADE's native
   usage store (opencode.db, omp session JSONL, claude-code transcripts). No
   interception, no daemon.
3. *"Per-ADE capture is a research spike"* → the spike is done: 6 ADEs
   surveyed; opencode/omp/claude-code captured per message; copilot-cli and
   grok TUI/headless have fixture-tested native readers; VS Code Insiders
   Copilot Chat is covered by ADR 0005; cursor = estimated via context-window
   occupancy (ADR 0002); stable vscode remains a reported gap.

**Current branch contents:**

- [x] Per-call schema (tokens only): `tokens{input,output,cache_read,cache_write}`,
      `model`, `provider`, `agent`, `task`, `session`, `message`, `ts`;
      optional `reasoning_tokens`, `duration_ms`, `ttft_ms`, `status`.
- [x] `metrics.jsonl` (append-only) per task dir + optional rendered `metrics.md`;
      watermarks + message-id dedup; state gitignored.
- [x] Triggers: opencode plugin (message events), omp extension
      (`assistant_message`/`turn_end`), claude-code `Stop` hook (`--auto`).
      `triggers/` is a managed path; `mds_customize.py` materializes per ADE
      selection.
- [x] Python tool (ADR 0001): `.agents/tools/metrics/mds_metrics.py` —
      `flush`/`render`/`summary`/`doctor`/`rollup`; fixture tests + GitHub
      Actions workflow.
- [x] Task/worktree-scoped database watermarks and JSONL file offsets;
      legacy database-global watermarks are ignored during transition.
- [x] copilot-cli SQLite reader with late-`cwd` watermark handling and UTC
      timestamp normalization; grok TUI/headless `turn_completed` reader with
      per-model `model_calls`; VS Code Insiders native-group reader with exact
      same-source accounting records, a locked write-ahead ledger, persistent
      task registry, and partial/cross-layout crash recovery (ADR 0005);
      Cursor estimate-only
      snapshots with stable semantic IDs, Windows/WSL discovery, and
      latest/peak per-conversation reporting.
- [x] OpenCode V2 type-based role filtering, OMP/Claude cross-task offset
      regressions, legacy flat doctor discovery, and project-qualified rollup
      keys; all are covered by synthetic fixtures.
- [x] PR #5 review-fix hardening: full OpenCode/copilot-cli reconciliation,
      JSONL consumed-byte rewrite detection, Claude last-wins reconciliation,
      escaped read-only SQLite URIs, controlled corrupt-store failures, strict
      metrics reads, finite token validation, Cursor invalid-JSON veto and
      stale-state recurrence recovery, OpenCode V1 timestamp normalization,
      symlink-safe trigger materialization/removal, shell-quoted workspace
      paths, exact per-workspace Claude hooks, strict trigger verification,
      settings-shape conflict reporting, user-level OMP discovery, task-scoped
      throttling, and terminal close-work drains.
- [x] `docs/metrics.md` (lifecycle: install → run → store) + index.
- [x] VS Code Insiders capture (ADR 0005), stable-VS Code gap, and Cursor
      estimated-capture handling (ADR 0002) reported in `docs/metrics.md`;
      live attribution limitations are explicit.
- [x] `/mds-close-work` renders `metrics.md` and adds `summary` output to close
      notes; missing metrics do not block closure.

**Deviations from the original subtasks:** `metrics.jsonl` (JSONL, not `.json`
— crash-safe + concurrent-ADE-safe); no cost / price table (tokens only);
`rollup` remains the aggregation command, while CI runs fixture suites rather
than live ADE data.

## Merge gate — DONE (2026-12-14)

- [x] Phases 1–7 complete (templates, gates, flows + fast track, doc definitions, customization + self-improvement, contribution tool).
- [x] Install dry-run passes (2026-12-14): full copy-model install against a mock workspace with the real harness content + a team customization — `default-setup` materializes the effective set + wires ADEs, `verify` passes, idempotent re-run, customizations override/add correctly.
- [x] `docs/` up to date.
- [x] Merged `feat/mds-install-flow` → `main`: PR #1 opened + merged (merge commit `bb9452f`, all 59 Conventional Commits preserved); previous version archived as tag `v0.1.0` (old `main` `b32bee5`); new version tagged `v1.0.0` (new `main`).
- [x] Phase 8 (metrics/usage tracking) delivered post-merge (2026-12-18 — tokens only, per-ADE triggers; price table skipped).

## Follow-ups (post-Phase 8)

Planned follow-ons to the metrics feature (tracked, not yet built):

- [ ] **Live ADE verification** — demonstrate task attribution for copilot-cli,
      grok TUI/headless, VS Code Insiders, and Cursor using a real task
      worktree; fixture tests do not establish live attribution. Stable and
      Windows-native VS Code stores, plus cross-source/checkpoint-only VS Code
      groups, remain separate verification gaps.
- [ ] **File split** — implemented on `refactor/metrics-module-split`, pending
      review/merge: `mds_metrics.py` is the thin CLI entry; schema/identity/
      time helpers live in `metrics_core.py`; shared paths in
      `metrics_paths.py`; state/JSONL/dedup in `metrics_state.py`; reporting in
      `metrics_reporting.py`; CLI commands in `metrics_commands.py`; and each
      ADE has its own `ade/<ade>.py`, with its fixture test beside it. The 151
      fixture tests are split with the same boundaries.
