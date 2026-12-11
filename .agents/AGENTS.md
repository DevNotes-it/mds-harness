# MDS Harness project instructions

This file is the canonical project-level instruction source for projects installed with MDS Harness. Installation links the project-root `AGENTS.md` to this file.

## Workspace

- The project root holds `.mds-harness` (the MDS Harness checkout; after install its `origin` is the team's harness repository and it sits on `main`) and the project's repositories as sibling folders.
- `.mds-harness/config.yaml` is the team's shared configuration. Its `harness` block records the canonical upstream `source_repository` and the installed `version` (plus `previous_version` and `updated` from `/mds-update`); its `repositories` list names every repository the project works with (`url`, `common_name`, `directory`, `default_branch`). Read it to resolve a `common_name` used in conversation to its `directory`.
- `.mds-user-config.yaml` in the project root holds local developer preferences (ADE selection). It is personal: never commit it and never write team configuration into it.
- `.agents/` is a real directory whose entries are links into `.mds-harness/.agents/`. Do not replace a link with a real file or change a link's target by hand; rerun the installation (attach `.mds-harness/install.md`), run `/mds-sync`, or run `/mds-update` to reconcile.

## Working rules

- Keep responses scannable: lead with the direct answer or status, use short headings and concise bullets, and state caveats, blockers and the next action clearly.
- Respect repository boundaries: changes and documents belong in the repository they concern, registered in `.mds-harness/config.yaml`. Cross-repository artifacts belong under `.mds-harness/artifacts/` when that folder exists.
- Protect the harness: treat `.mds-harness/` as internal MDS Harness documentation and tooling. Do not modify it during project work unless the developer explicitly asks to improve or update MDS Harness.
- Ask before destructive actions: never delete, move or rename files, folders or repositories, change remotes, or push, without the developer's explicit approval.
- When a command or step reports a conflict, preserve the existing file and report the conflict; never overwrite it silently.