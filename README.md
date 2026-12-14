# MDS Harness

MDS Harness is a versioned, installable toolkit that sets up AI-agent working environments for projects: it installs a pinned release into a project, materializes the project's instructions and commands into the agent development environments (ADEs) you use, and keeps the setup consistent across runs. It is part of the MDS family (MDSCloud, MDSLab, MDS Harness) by DevNotes.

## What it does

- **Installs a pinned release** into `.mds-harness/` in your project root, so the project always runs a known version of the toolkit. During install, `origin` is retargeted to your team's own harness repository (the canonical upstream source and installed version are recorded in `config.yaml`), and the team's `main` branch is created from the pinned release.
- **Materializes shared resources**: the project's instructions (`AGENTS.md`) and commands are copied into the project as an **effective set** — the harness defaults with the team's customizations overlaid — so every ADE reads the same instructions and commands (`/mds-update`, `/mds-config`).
- **Configures your ADEs**: during installation you choose which tools to set up — `opencode`, `claude-code`, `copilot-cli`, `vscode`, `cursor`, `omp` — and the installer wires exactly the directories each tool reads.
- **Verifies the result**: a built-in check confirms the effective set and every ADE link is correct, and reports conflicts instead of overwriting anything.
- **Manages a multi-repo workspace**: `.mds-harness/config.yaml` registers the project's repositories so agents resolve names to folders consistently.

## Quick start

Fetch a pinned release into your project root (a detached `HEAD` at the tag):

```sh
git clone --branch v1.0.0 git@github.com:DevNotes-it/mds-harness.git .mds-harness
```

Use any release tag; list them with `git ls-remote --tags git@github.com:DevNotes-it/mds-harness.git`.

This command is the mechanical first step only. A working setup — a retargeted
`origin`, `config.yaml`, the materialized effective set, and your ADEs wired —
comes from the agent-driven [Install](#install) below.

## Install

MDS Harness is installed by an agent, bootstrapped from [install.md](install.md):

1. Clone this repository anywhere: `git clone git@github.com:DevNotes-it/mds-harness.git`
2. Open an agent session at your **project root** and attach the cloned `install.md` as context (or point the agent at it).
3. Prompt: **"install mds harness"**.

The agent walks through the steps in [install/steps.yaml](install/steps.yaml):

1. Clone the pinned release into `.mds-harness`
2. Retarget `origin` to your team's harness repository and record the source + version in `config.yaml`
3. Choose the ADEs to configure and record your identity (saved locally in `.mds-user-config.yaml`)
4. Materialize the effective set (harness defaults + your customizations) into `.agents/` and wire the selected ADEs
5. Verify the effective set and every ADE link
6. Set up the workspace: clone configured repositories to their `directory` paths, register repositories found on disk, and guide the first projects
7. Summarize and tell you to reload your ADEs

To re-run or repair, attach `.mds-harness/install.md` the same way. Reruns are safe: the effective set is refreshed, conflicts are reported, nothing unmanaged is overwritten.

## Commands

After installation these slash commands are available (prefix `mds-`):

- **`/mds-update [version]`** — move `.mds-harness` to a release (or the latest) via the manifest-driven update tool: a dry-run `plan`, then `apply` stages + backs up + replaces managed paths + bumps `version`/`previous_version`/`updated` in `config.yaml` + verifies, then re-runs the install steps and opens a PR/MR. Team data is never touched.
- **`/mds-sync`** — keep every repository (including `.mds-harness`) on its default branch, clean and up to date, reconcile the install, register cloned repositories, and reconcile `config.yaml` with the on-disk structure.
- **`/mds-config`** — change settings: the local ADE selection (`.mds-user-config.yaml`) or the team repository list (`.mds-harness/config.yaml`), then re-run setup and verify.
- **`/mds-project-create`** / **`/mds-project-edit`** — create a project and assign repositories, or edit an existing project (name, description, docs location, membership).
- **`/mds-changelog [repo]`** — generate a changelog from Conventional Commits for a repository: run the deterministic tool, format it with the changelog-format skill, then offer to save and commit it.
- **`/mds-contribute`** — contribute an improvement to the MDS Harness upstream via a fork-based PR/MR (your own `gh` / `glab` login); serves the self-improvement "contribute upstream" path.
- **`/mds-start-work`** / **`/mds-resume-work`** / **`/mds-close-work`** — move a ticket through the SDLC: start (worktree + artifacts + draft PR/MR), resume (task state + next step), close (verify pushed, clean up, flip status).

## Layout after installation

```text
<project-root>/
  .mds-harness/                     # MDS Harness checkout (origin = your team repo, on main)
  .mds-user-config.yaml     # local ADE selection + developer identity (never committed)
  AGENTS.md                 # link to .agents/AGENTS.md
  .agents/                  # real dir: the materialized effective set (copies)
  <group folders>/          # optional subfolders that group repositories
    <repository>/           # at its `directory` path in .mds-harness/config.yaml
```

## Repository layout

| Path | Purpose |
|---|---|
| [install.md](install.md) | Bootstrap entry point: attach as context, then "install mds harness" |
| [install/steps.yaml](install/steps.yaml) | The installation steps, in order |
| [install/steps/](install/steps/) | One file per step: rules, questions, and the setup/verify blocks |
| [.agents/AGENTS.md](.agents/AGENTS.md) | Project instructions materialized into installed projects |
| [.agents/commands/](.agents/commands/) | Slash commands installed into projects (`/mds-update`, `/mds-sync`, `/mds-config`) |
| [.agents/tools/](.agents/tools/) | Deterministic Python tools: `update/`, `customize/`, `changelog/` |
| [customizations/](customizations/README.md) | Project-wide customizations that override harness defaults |
| [config.example.yaml](config.example.yaml) | Template for the team's `.mds-harness/config.yaml` |
| [docs/](docs/README.md) | User documentation: installation, commands, configuration, workspace layout |

## Roadmap

- MCP integrations as separate repositories (`mds-mcp-gdrive`, `mds-mcp-jira`, …) that the harness can include

## Naming

- Product: **MDS Harness**
- Command prefix: **`mds-`** (`/mds-update`, `/mds-sync`, `/mds-config`)
- Related repositories: `mds-mcp-*` for MCP servers

## License

MDS Harness is licensed under the **Apache License 2.0** with the **Commons Clause** condition: you may use it for any purpose — including inside a company and for building and selling your own products — and you may contribute changes, embed it, and redistribute it. The one right withheld is **selling the MDS Harness software itself**: you may not charge for it, or take it, rename it, and offer it as your own solution. See [LICENSE](LICENSE) for the full terms.