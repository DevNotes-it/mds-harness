# GitHub Project Boilerplate · Analysis Workflow + Role Chat Modes

End-to-end lightweight process and artifacts for features: Intake → PRD → Design → Decisions (ADR) → Implementation → Delivery, with guided role chat modes (Coordinator, BA, Architect, QA, DevOps).

This repo provides a pragmatic boilerplate for starting a new project/repository with a consistent, lightweight process for gathering requirements, shaping product/design docs, recording decisions, and shipping with quality.

Use it as a starting point and adapt to your domain, architecture, and tech stack. Most files are short templates meant to be extended as your project grows.

> Note: The end-to-end Analysis Workflow is documented here: [analysis-workflow.readme.md](GH-Copilot-Boilerplate/docs/analysis-workflow.readme.md).
> Start there for the step-by-step process, artifact map, and roles.

## Start here (5‑minute setup)

1. Copy the boilerplate into a clean folder (including dotfiles like `.github/`). For zsh on Linux:

```bash
# from the repo root
mkdir my-new-project
cp -a GH-Copilot-Boilerplate/. my-new-project/
code my-new-project
```

## What’s included

- [.github/](GH-Copilot-Boilerplate/.github/)
  - [ISSUE_TEMPLATE/requirements-intake-feature.md](GH-Copilot-Boilerplate/.github/ISSUE_TEMPLATE/requirements-intake-feature.md) — lightweight intake for features/requirements.
  - [pull_request_template.md](GH-Copilot-Boilerplate/.github/pull_request_template.md) — consistent, review‑friendly PRs.
  - [chatmodes/](GH-Copilot-Boilerplate/.github/chatmodes/) — role modes for Copilot Chat (analysis coordinator, architect, BA, QA, DevOps).
  - [instructions/](GH-Copilot-Boilerplate/.github/instructions/) — focused role instructions (frontend, backend, QA, DevOps) you can tailor to your stack.
  - [prompts/generate-role-instructions.prompt.md](GH-Copilot-Boilerplate/.github/prompts/generate-role-instructions.prompt.md) — helper prompt to generate or refine role instructions.
- [GH-Copilot-Boilerplate/docs/](GH-Copilot-Boilerplate/docs/)
  - [analysis-workflow.readme.md](GH-Copilot-Boilerplate/docs/analysis-workflow.readme.md) — the step‑by‑step workflow to go from intake → PRD → plan → ADRs → delivery.
  - [prd/_templates/FEATURE_PRD.template.md](GH-Copilot-Boilerplate/docs/prd/_templates/FEATURE_PRD.template.md) — minimal PRD scaffold you can extend.
  - [adr/_templates/0000-template.md](GH-Copilot-Boilerplate/docs/adr/_templates/0000-template.md) — Architecture Decision Record template.
  - [topics/implementation-plan.md](GH-Copilot-Boilerplate/docs/topics/implementation-plan.md) — delivery plan outline (cut into issues and milestones).
  - [topics/_templates/FEATURE_README.template.md](GH-Copilot-Boilerplate/docs/topics/_templates/FEATURE_README.template.md) — feature‑level README template.
- [.vscode/settings.json](GH-Copilot-Boilerplate/.vscode/settings.json) — small editor defaults to keep the experience consistent.

Recommended working order you can find in [GH-Copilot-Boilerplate/docs/analysis-workflow.readme.md](GH-Copilot-Boilerplate/docs/analysis-workflow.readme.md).

## Adaptation checklist (adjust to your stack)

- Brownfield-friendly: safe to add to an existing repo; it only introduces docs and `.github` config, with no impact on runtime or builds.
- Update role instructions in `.github/instructions/*.instructions.md` to match your languages, frameworks, and tooling (if necessary, because it currently targets `docs/tech-stack/` which you should have always up-to-date).
- Adjust the `applyTo` pattern in Copilot instructions (currently set to `"**/apps/web/**"`) to match your project structure. This boilerplate is designed for monorepo stack approaches, so update the path patterns accordingly.
- Extend ADR template with any org‑specific metadata (reviewers, decision status taxonomy).
- Wire project labels, CODEOWNERS, and workflows as needed (optional, not included by default).

## Learn more

- Analysis workflow details: [GH-Copilot-Boilerplate/docs/analysis-workflow.readme.md](GH-Copilot-Boilerplate/docs/analysis-workflow.readme.md)
- Chat modes overview: [GH-Copilot-Boilerplate/.github/chatmodes/](GH-Copilot-Boilerplate/.github/chatmodes/)
- Role instructions: [GH-Copilot-Boilerplate/.github/instructions/](GH-Copilot-Boilerplate/.github/instructions/)

---

Questions or suggestions? Open an issue using the requirements intake template or start a PR with your proposal.
