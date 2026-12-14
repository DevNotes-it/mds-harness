# Installation

An agent installs MDS Harness into a project. You bootstrap it from
`install.md`; the agent then runs a fixed set of steps and reports what it did.

## Start

1. Clone this repository somewhere on your machine.
2. Open an agent session at your **project root** — the folder that will hold
   `.mds-harness/` and your project's repositories.
3. Attach the cloned `install.md` as context and prompt: **"install mds harness"**.

To re-run or repair an existing install, attach `.mds-harness/install.md` the
same way. Re-runs are idempotent: the installer detects the install state,
resumes from the first incomplete point, refreshes the effective set, and reports
conflicts without overwriting.

## Install modes

The installer detects where the installation stands first:

| Situation | Detected by | What runs |
|---|---|---|
| **First install** | no team config yet — `config.yaml` missing, or `origin` still points to the upstream source | `.mds-harness` holds a clone of the original MDS Harness repo; the install **changes `origin` to the team repo**, creates the config, then `workspace-setup` registers the repos on disk and guides the first projects |
| **Configured workspace** | `config.yaml` exists + is populated + `origin` is the team repo (a new developer who cloned the already-configured team harness repo, or a re-run) | skips clone + retarget; materializes the effective set; `workspace-setup` clones the configured repositories to their `directory` paths — projects are not re-guided |
| **Partial / resumed** | mixed state (config created but not retargeted, setup half-done) | reports what is done and missing, runs the steps in order; settled answers are reused |

## Steps

The agent runs these in order (from `install/steps.yaml`):

| Step | Does |
|---|---|
| main-session | Sets the install rules: ask before mutating, one question at a time. |
| clone-release | Clones the pinned release tag into `.mds-harness/`. |
| retarget-repository | Points `origin` at your team repo, creates `config.yaml`, creates + pushes `main`. |
| project-layout | Explains the layout the install produces (no writes). |
| choose-ades | Asks which ADEs to configure; saves the choice to `.mds-user-config.yaml`. |
| capture-identity | Records the developer identity (name + git email; detected from git, confirmed or corrected) in `.mds-user-config.yaml`. Optional — never blocks the install. |
| default-setup | Materializes the effective set (harness defaults + customizations) into `.agents/` and wires the selected ADEs. |
| verify | Checks the effective set and every ADE link; reports problems, changes nothing. |
| workspace-setup | Materializes the workspace: clones configured repositories to their `directory` paths; on a first install, registers repos found on disk and guides the first projects. |
| complete-installation | Summarizes; tells you to reload your ADEs. |

## What it asks for

The install never guesses. On a first install it asks for:

- a **release tag** to clone (e.g. `v0.1.0`),
- your **team harness repository URL** — a clean, empty Git repo (required; the
  install stops without it),
- your **ADE selection**,
- your **developer identity** — name + git email, detected from git and
  confirmed or corrected (an optional handle; skippable),
- per repository found on disk: its **platform** (`github` / `gitlab`; a
  host-based suggestion is offered but never applied without confirmation),
- per first project: `id`, `name`, `description`, and which repositories
  belong to it (groupings from the subfolder structure are suggested).

On a configured workspace it asks nothing that the config already answers —
it materializes what is missing and reports the rest.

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
