# User documentation

How to use MDS Harness: install it, run its commands, configure it, and
understand the workspace it creates.

| Page | What it covers |
|---|---|
| [installation.md](installation.md) | Bootstrap, the install steps, and the retarget model. |
| [commands.md](commands.md) | `/mds-update`, `/mds-sync`, `/mds-config`, `/mds-changelog`, `/mds-contribute`, projects (`/mds-project-create`, `/mds-project-edit`), and the work lifecycle (`/mds-start-work`, `/mds-resume-work`, `/mds-close-work`). |
| [configuration.md](configuration.md) | `config.yaml` and `.mds-user-config.yaml`. |
| [workspace-layout.md](workspace-layout.md) | The project-root layout, effective set, and the single source of truth for per-task worktrees. |
| [customization.md](customization.md) | Overriding harness defaults: precedence, where customizations live, self-improvement, and update conflict handling. |
| [templates.md](templates.md) | The SDLC document, handover, and GitHub ruleset templates MDS Harness ships. |
| [metrics.md](metrics.md) | Per-task LLM usage metrics: background capture, data format, triggers, and known gaps. |
| [releases.md](releases.md) | Automated tags and GitHub releases driven by Conventional Commits. |
| [flows/](flows/README.md) | The SDLC flows, gates, and where planning artifacts live. |

Maintainer-only design docs (PRD, PDR, ADR, architecture) live in
[design/](design/README.md). They are never linked into installed projects.
