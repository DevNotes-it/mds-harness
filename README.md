# GitHub Project Boilerplate: Requirements → PRDs → Design → ADRs → Delivery

This repo provides a pragmatic boilerplate for starting a new project/repository with a consistent, lightweight process for gathering requirements, shaping product/design docs, recording decisions, and shipping with quality.

Use it as a starting point and adapt to your domain, architecture, and tech stack. Most files are short templates meant to be extended as your project grows.

## Start here (5‑minute setup)

1. Copy the boilerplate into a clean folder (including dotfiles like `.github/`). For zsh on Linux:

```bash
# from the repo root
mkdir my-new-project
cp -a GH-Copilot-Boilerplate/. my-new-project/
code my-new-project
```

## What’s included

- `.github/`
  - `ISSUE_TEMPLATE/requirements-intake-feature.md` — lightweight intake for features/requirements.
  - `pull_request_template.md` — consistent, review‑friendly PRs.
  - `chatmodes/*.chatmode.md` — role modes for Copilot Chat (analysis coordinator, architect, BA, QA, DevOps).
  - `instructions/*.instructions.md` — focused role instructions (frontend, backend, QA, DevOps) you can tailor to your stack.
  - `prompts/generate-role-instructions.prompt.md` — helper prompt to generate or refine role instructions.
- `GH-Copilot-Boilerplate/docs/`
  - `analysis-workflow.md` — the step‑by‑step workflow to go from intake → PRD → plan → ADRs → delivery.
  - `prd/_templates/FEATURE_PRD.template.md` — minimal PRD scaffold you can extend.
  - `adr/_templates/0000-template.md` — Architecture Decision Record template.
  - `topics/implementation-plan.md` — delivery plan outline (cut into issues and milestones).
  - `topics/_templates/FEATURE_README.template.md` — feature‑level README template.
- `.vscode/settings.json` — small editor defaults to keep the experience consistent.

Recommended working order you can find in `docs/analysis-workflow.readme.md`.

## Adaptation checklist (adjust to your stack)

- Update role instructions in `.github/instructions/*.instructions.md` to match your languages, frameworks, and tooling (if necessary, because it currently targets `docs/tech-stack/` which you should have always up-to-date).
- Adjust the `applyTo` pattern in Copilot instructions (currently set to `"**/apps/web/**"`) to match your project structure. This boilerplate is designed for monorepo stack approaches, so update the path patterns accordingly.
- Extend ADR template with any org‑specific metadata (reviewers, decision status taxonomy).
- Wire project labels, CODEOWNERS, and workflows as needed (optional, not included by default).

## Learn more

- Analysis workflow details: `GH-Copilot-Boilerplate/docs/analysis-workflow.md`
- Chat modes overview: `GH-Copilot-Boilerplate/.github/chatmodes/`
- Role instructions: `GH-Copilot-Boilerplate/.github/instructions/`

---

Questions or suggestions? Open an issue using the requirements intake template or start a PR with your proposal.
