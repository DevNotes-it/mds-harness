# Workspace setup

After verify passes, this step materializes the workspace: repositories
registered in `config.yaml` are cloned to their `directory` paths, and on a
first install the developer registers repositories and defines the first
projects.

## 1. Read the config

Read `projects` and `repositories` from `.mds-harness/config.yaml`. The config
state decides what runs:

| Config state | Runs |
|---|---|
| Both empty (first install) | Register repositories found on disk (2), then guided first projects (3) |
| `repositories` populated, `projects` empty | Materialize (2a), then guided first projects (3) |
| Both populated (configured workspace / a new developer) | Materialize (2a) only; report existing projects; never re-guide |

## 2. Register repositories found on disk

Only when `repositories` is empty. Scan the workspace for Git repositories
that are not registered — at any depth, so repositories inside group subfolders
are found (skip `.mds-harness/`, `node_modules/`, and other build or cache
noise). For each:

1. Propose an entry (`url`, `common_name`, `directory` path relative to the
   project root, `default_branch`) for the developer's approval before writing
   to `config.yaml`, preserving existing comments and order.
2. Ask the repository's **platform** (`github` / `gitlab`). If the remote URL's
   host indicates one, mention it as a suggestion but never set it without
   confirmation.

Ask one repository at a time. A developer may skip registration entirely;
record the skip and continue.

## 2a. Materialize configured repositories

For each entry in `repositories`:

- **`directory` exists and is a Git repository** — report `exists` and skip.
  Check that `origin` matches the entry's `url`; report a mismatch, never
  change the remote.
- **`directory` is missing** — offer to clone it. Create parent directories
  when the path has subfolders (`backend/api`). Show the exact command and ask
  once for the batch:

  ```sh
  git clone <url> <directory>
  ```

- **`directory` exists but is not a Git repository** — report the conflict and
  skip. Never delete, move or overwrite it.

When `projects` and `repositories` were both already populated (a configured
workspace, e.g. a new developer who cloned the team harness repo), skip
section 2 entirely and report the existing projects. Repositories found on
disk that are not in the config are reported in one line pointing to
`/mds-sync`; registration is not repeated here.

## 3. Guided first projects

Only when `projects` is empty. Walk the developer through the first projects,
one at a time:

1. Ask for the project's `id` (stable, lowercase kebab), `name`, and
   `description`.
2. Ask which registered repositories belong to it. Suggest groupings from the
   existing subfolder structure (e.g. everything under `backend/` for a
   backend project) to speed up the answer; the developer confirms or edits.
3. Write the project and the repositories' `projects` references to
   `config.yaml`, preserving existing comments and order.
4. Ask: **add another project, or stop?** Stop when the developer says stop;
   `/mds-project-create` and `/mds-project-edit` can add or change projects
   later.

## 4. Report

Print one status line per repository materialized or registered and per
project created (`mds-install: workspace-setup ...`), then a summary:
repositories cloned, already present, or skipped; projects created; any
conflicts left for the developer.
