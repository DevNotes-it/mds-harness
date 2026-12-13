# Installation

An agent installs MDS Harness into a project. You bootstrap it from
`install.md`; the agent then runs a fixed set of steps and reports what it did.

## Start

1. Clone this repository somewhere on your machine.
2. Open an agent session at your **project root** — the folder that will hold
   `.mds-harness/` and your project's repositories.
3. Attach the cloned `install.md` as context and prompt: **"install mds harness"**.

To re-run or repair an existing install, attach `.mds-harness/install.md` the
same way. Re-runs are idempotent: correct links are kept, conflicts are
reported, nothing is overwritten.

## Steps

The agent runs these in order (from `install/steps.yaml`):

| Step | Does |
|---|---|
| main-session | Sets the install rules: ask before mutating, one question at a time. |
| clone-release | Clones the pinned release tag into `.mds-harness/`. |
| retarget-repository | Points `origin` at your team repo, creates `config.yaml`, creates + pushes `main`. |
| project-layout | Explains the layout the install produces (no writes). |
| choose-ades | Asks which ADEs to configure; saves the choice to `.mds-user-config.yaml`. |
| default-setup | Creates the shared and ADE-specific links. |
| verify | Checks every link; reports problems, changes nothing. |
| complete-installation | Summarizes; tells you to reload your ADEs. |

## What it asks for

The install never guesses. It asks for:

- a **release tag** to clone (e.g. `v0.1.0`),
- your **team harness repository URL** — a clean, empty Git repo (required; the
  install stops without it),
- your **ADE selection**.

## Retarget model

- The first clone has the canonical upstream as `origin` and a detached `HEAD`
  at the release tag.
- `retarget-repository` then points `origin` at your **team's** harness
  repository, creates `main` from the pinned release, commits `config.yaml`,
  and pushes to the team repo only.
- `config.yaml` records the canonical `source_repository` and the installed
  `version`, so later updates know where releases come from.
- The upstream is never pushed to.

## After install

Reload or restart each selected ADE (VS Code: **Developer: Reload Window**).
For day-to-day use see [commands.md](commands.md).
