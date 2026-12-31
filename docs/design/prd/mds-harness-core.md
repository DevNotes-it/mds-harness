# PRD: MDS Harness (core)

| Field  | Value                                             |
| ------ | ------------------------------------------------- |
| Status | Draft                                             |
| Owner  | Dariusz Luber                                     |
| Date   | 2026-07-17                                        |
| Scope  | Core product — features required before `main`    |

## Summary

MDS Harness is a versioned, installable toolkit that sets up a consistent
AI-agent working environment in a project. It installs a pinned release into
`.mds-harness/`, links project instructions and commands into the agent
development environments (ADEs) a team uses, keeps a multi-repo workspace in
sync, and provides the SDLC templates, gates, and flows to govern the work —
without slowing it down. It is part of the MDS family (MDSCloud, MDSLab,
MDS Harness).

## Goals

- Install a known, versioned harness release into any project in a few steps.
- Give every ADE the same instructions and commands (one source of truth).
- Provide SDLC document templates and the gates/flows that use them.
- Keep multi-repo workspaces clean and current (default branch, up to date).
- Let teams customize without forking, and contribute improvements back.
- Bring quality and standards without slowing work down.

## Non-goals

- Not an IDE, runtime, or agent itself — it configures and governs them.
- Not a replacement for a project's own docs — it links to and governs them.
- v1 excludes MCP integrations (separate future repos). Hook configs are
  excluded by default — the one exception is **per-ADE metrics-capture
  triggers** (Phase 8): thin, read-only, ADE-lifecycle triggers that invoke a
  single shared Python tool. No daemon, no live interception of model calls.

## Users

- **Developers** working across one or more repos with AI agents.
- **Team leads / maintainers** standardizing the harness for a team.
- **AI agents** operating inside the installed environment.

## Functional requirements

Grouped by area. These are *what* the product does; the *how* lives in ADRs.

### Install & setup

- Bootstrap by attaching `install.md` and prompting "install mds harness"
  (avoids the chicken-and-egg of a slash command).
- Clone a pinned release into `.mds-harness/`; retarget `origin` to the team's
  harness repo; record source + version in config.
- Choose ADEs (opencode, claude-code, copilot-cli, vscode, cursor, omp); create
  the links each needs; verify every link; safe to rerun (idempotent).

### Commands

- `/mds-update [version|branch]` — move to a release, branch, or latest; record
  the version trail; re-run setup.
- `/mds-sync` — keep repos on their default branch, clean, up to date; reconcile
  links; register repositories.
- `/mds-config` — change the ADE selection or the repository list.

### SDLC templates & gates

- Templates for: PRD, PDR, ADR, task definition, implementation plan, meeting
  notes, user stories.
- Gates defining when each document type must be created.

### Flows & fast track

- Defined flows for how work moves through the SDLC.
- A fast track for small changes/fixes: lightweight, but always in a task root
  (`.worktrees/<project>/<ticket>-<slug>/`) with a team harness worktree,
  aligned bare branches, and draft PR/MRs created after explicit approval.

### Workspace & documentation

- Per-repo documentation definitions (where docs, ADRs, architecture live),
  brownfield-aware.
- User documentation in `docs/`, always kept up to date.

### Customization & self-improvement

- Project-wide and repo-specific customizations (templates, agents, skills)
  that survive updates, applied via a hierarchy at install time.
- Self-improvement: an agent stages a skill improvement, then promotes it,
  contributes it upstream, or discards it.

### Contribution & update

- Contribute improvements back to mds-harness as a PR/MR.
- Manifest-driven update: managed paths are replaced, team data is preserved,
  applied through a reviewed PR.

### Metrics & usage tracking

- Per-task LLM usage capture: thin per-ADE triggers (opencode, omp,
  claude-code) invoke one shared Python tool that reads each ADE's native
  usage store and appends to the task's committed `metrics.jsonl`.
- Task artifacts and metrics live in the task's team harness worktree; the
  resolver supports a cwd inside the task's harness worktree or a
  project-repository worktree and retains legacy shared-artifact fallbacks.
- Tokens only — no cost computation; no price table is shipped.
- Rendered `metrics.md` per task; `rollup` aggregates across tasks (CI entry
  point). Capture is background + idempotent; gaps degrade + report.

## Non-functional requirements

- **Quality without slowdown** — every gate/flow is weighed against not slowing
  work down; the fast track exists for this.
- **Readable content** — short sentences, bullet points, easy to review, not too
  long.
- **Docs always up to date** — docs change with the feature they describe.
- **Token efficiency** — deterministic work is a tool, not agent steps.
- **Cross-platform** — Linux, macOS, Windows; multiple ADEs.
- **Safe & idempotent** — reruns never overwrite; conflicts are reported.

## Release scope

The features above, tracked as a checklist in `.memory/implementation-plan.md`.
This PRD is the durable requirements source; `.memory/` holds working notes and
tracking during development.

## Open questions

Tracked in `.memory/main-features-requirements.md` (Open questions list).

## Change log

| Date       | Change                          | Status |
| ---------- | ------------------------------- | ------ |
| 2026-07-17 | Created from working memory     | Draft  |
| 2026-12-18 | Phase 8: per-task metrics + usage tracking (tokens only, per-ADE triggers) | Shipped |
