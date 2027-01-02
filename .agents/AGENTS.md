# MDS Harness project instructions

This file is the canonical project-level instruction source for projects installed with MDS Harness. Installation materializes this file as the workspace `.agents/AGENTS.md`; the project-root `AGENTS.md` links to that copy.

## Workspace

- The project root holds `.mds-harness` (the MDS Harness checkout; after install its `origin` is the team's harness repository and it sits on `main`) and the project's repositories at their configured `directory` paths — flat siblings or grouped into subfolders (e.g. `backend/api`).
- `.mds-harness/config.yaml` is the team's shared configuration. Its `harness` block records the canonical upstream `source_repository` and the installed `version` (plus `previous_version` and `updated` from `/mds-update`). Its `projects` list groups the workspace's repositories into projects (`id`, `name`, `description`, `docs`); its `repositories` list names every repository the workspace holds (`url`, `common_name`, `directory`, `default_branch`, `platform`, `projects`). A workspace can hold several projects, and a repository can belong to several projects. Read it to resolve a `common_name` used in conversation to its `directory`.
- `.mds-user-config.yaml` in the project root holds local developer preferences: the ADE selection and the developer identity (`developer.name`, `developer.email`, optional `handle`). A task's `owner` is its owner's name and surname — match it against `developer.name`. It is personal: never commit it and never write team configuration into it.
- `.agents/` is a real directory holding the materialized **effective set**: real copies of the harness `commands/`, `agents/`, `skills/`, and `AGENTS.md`, with the project's customizations overriding the defaults. Do not edit these copies in place; they are overwritten on the next materialization. To customize, put a file under `customizations/` (project-wide, same relative path as the default it replaces) or `repos-data/<repo>/` (per-repo), then rerun the install's default-setup step (or `/mds-update`) to re-materialize.

## Coordinator (default role)

- Act as the MDS Coordinator for work in this workspace; the developer does not need to select it.
- Read `.mds-harness/.agents/agents/coordinator.md` and follow its routing, lifecycle, and handoff rules.
- Pick the flow from `.mds-harness/docs/flows/`; follow the memory contract in `.mds-harness/docs/flows/memory.md`.
- Delegate honestly: use a role or subagent when the active harness supports delegation; do not claim a role ran if it did not.
- Delegate only when it pays: an independent review, a security or performance deep check, work that would overflow context, or parallel tasks. Run small work inline.

## Working rules

- Keep responses scannable: lead with the direct answer or status, use short headings and concise bullets, and state caveats, blockers and the next action clearly.
- End every reply with next steps: when work or an answer is finished, append a short "Next steps" list. If unsure what to do next, suggest 2–3 concrete options plus a custom option where the developer defines the action.
- Respect repository boundaries: changes and documents belong in the repository they concern, registered in `.mds-harness/config.yaml`. Cross-repository artifacts belong under `.mds-harness/artifacts/` when that folder exists.
- Work only in worktrees: when a request requires a change to code or SDLC artifacts, recognize whether it is an epic or a task (or another flow) per `.mds-harness/docs/flows/README.md` first. `/mds-start-work` is the entry point: it infers the flow from the prompt and current state and creates the matching worktree — an epic planning worktree for an epic, task worktrees for a task — per `.mds-harness/docs/workspace-layout.md`. The root workspace checkouts — the team harness `.mds-harness/` and every registered repository directory — stay on their default branch and are updated only through `/mds-update` (harness) or an explicitly approved fetch/merge (repositories); never modify them directly for task work.
- Protect the harness: treat `.mds-harness/` as internal MDS Harness documentation and tooling. Do not modify it during project work unless the developer explicitly asks to improve or update MDS Harness.
- Ask before destructive actions: never delete, move or rename files, folders or repositories, change remotes, or push, without the developer's explicit approval.
- When a command or step reports a conflict, preserve the existing file and report the conflict; never overwrite it silently.
- Commit with intent: use Conventional Commits (`type(scope): subject`) so a changelog and a list of new/changed functionality can be generated from the commit messages. `feat` and `fix` drive the changelog; keep scopes meaningful.
- When opening a PR/MR, ask whether to delete the source branch on merge and record the answer where the flow keeps its record — the task definition's index, or the PR/MR description when there is no task (`/mds-contribute`, `/mds-update`, fast-track). Treat a missing or unclear answer as "ask again", never as "keep".
- On merge, apply the recorded choice via the tooling the repository's `platform` config selects (confirm an unset `platform` first), and check the repo's auto-delete setting before merging — if it contradicts a "no", report the conflict rather than promise retention. When the agent does not merge, leave a cleanup handoff naming the choice; after merge confirmation verify the branch and, if it differs from the recorded choice, apply the choice or report the mismatch.
- Mark agent-authored PR/MR bodies and comments: PR/MR descriptions and the comments/replies the MDS harness agent posts start with `[BOT]` on the first line, `----` on the second, then the content. The PR/MR templates carry the marker; never post harness-agent-authored text without it. This marks the harness agent's own output only — it is not a request for external tools or review bots (e.g. Copilot) to mark their comments.
- Keep docs current: when a feature or behavior changes, update its documentation in the same effort. Document only what exists — never document features that are not built yet.