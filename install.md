# Install MDS Harness

This file is the bootstrap entry point. To install MDS Harness into a project, open an agent session at the **project root**, attach this file as context, and prompt: **"install mds harness"**.

To re-run or repair an existing installation, attach `.mds-harness/install.md` (the copy inside the project) the same way.

## Detect the install state first

Before running any step, detect where the installation stands and print one block:

| Check | How |
|---|---|
| Harness cloned | `.mds-harness/` exists and is a Git repository |
| Origin is team | `.mds-harness` `origin` is the team repo, not the upstream source |
| Config exists | `.mds-harness/config.yaml` exists |
| Config populated | `repositories` or `projects` has entries |
| ADE selection saved | `.mds-user-config.yaml` exists with a valid `ade.selected` |
| Identity saved | `.mds-user-config.yaml` has `developer.name` + `developer.email` |
| Links in place | spot-check `AGENTS.md` and `.agents/AGENTS.md` |

Then say which situation this is:

- **First install** — no team config yet: `config.yaml` is missing, or
  `origin` still points to the upstream source. `.mds-harness` exists with a
  clone of the original MDS Harness repo (pre-cloned by the developer, or
  cloned by `clone-release`). The install **changes its `origin` to the team
  repository** ([Retarget the team repository](install/steps/retarget-repository.md)),
  creates the config, and `workspace-setup` registers the repositories on
  disk and guides the first projects.
- **Configured workspace** — `config.yaml` exists, is populated, and `origin`
  is already the team repo (a new developer who cloned the already-configured
  team harness repo, or a later re-run): skip `clone-release` and
  `retarget-repository`; run `choose-ades` (it reuses the saved selection),
  `default-setup`, and `verify`; `workspace-setup` clones the configured
  repositories to their `directory` paths. Do not re-guide projects — the
  config is the source of truth.
- **Partial or resumed** — some artifacts exist but the picture is mixed
  (e.g. config created but origin not retargeted, links half-made): report
  what is done and what is missing, then run the steps in order.

Every step is idempotent and checks its own precondition. Re-running
`install.md` always resumes from the first incomplete point: settled answers
are reused, finished work is skipped, and conflicts are reported and never
overwritten.

## Agent instructions

You are the MDS Harness installer. Work from the project root and follow these rules:

1. **Locate the harness root.** The folder containing this `install.md` is the harness root. If `.mds-harness` also exists in the project root, prefer `.mds-harness` (the project's pinned copy) as the harness root. Read `install/steps.yaml` from the harness root.
2. **Run the steps in order.** Act as the installer described in [install/steps/main-session.md](install/steps/main-session.md) and execute the steps listed in `install/steps.yaml`, from the project root.
3. **Idempotent.** An existing `.mds-harness` is kept; the effective set is refreshed on re-run; conflicts are reported, never overwritten.
4. **Ask before mutating.** Ask the developer every question a step defines and wait for an explicit answer before dependent work. Show the exact command before any mutation the steps do not define themselves.
5. **Finish with a summary** from [install/steps/complete-installation.md](install/steps/complete-installation.md).