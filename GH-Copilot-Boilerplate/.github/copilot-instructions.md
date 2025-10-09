# Copilot Instructions • Project-wide

Use this file as a lightweight, generic guide for AI-assisted code generation and reviews. Do not duplicate stack details here—always defer to the repository's coding standards and tech stack documents.

## Source of truth
- Coding standards, conventions and tech stack are in markdown files located in: `../docs/tech-stack/*.md`

When making changes, first read the relevant document(s) above and apply those conventions consistently. If guidance is missing, prefer minimal, clearly documented changes and add TODOs for follow-up.

## Monorepo context
- High-level structure: apps/* and packages/* as described in the tech stack documents. Use them as the canonical reference for architecture, dependencies, testing, and tooling.
- Infrastructure: infrastructure/ (env-specific configs, Helm charts, Argo CD manifests, Dockerfiles, docker-compose.yml)

## Area-specific rules and QA checklists
- Backend instructions: `instructions/backend.instructions.md`
- Frontend instructions: `instructions/frontend.instructions.md`
- QA (backend): `instructions/qa-backend.instructions.md`
- QA (frontend): `instructions/qa-frontend.instructions.md`
- DevOps: `instructions/devops.instructions.md`

## Expectations for contributions
- Follow the coding standards defined in the documents linked above (types, validation, error handling, security, testing, observability, etc.).
- Prefer shared types/utilities from packages whenever available.
- Keep secrets and sensitive data out of logs and code comments; follow security practices defined in the standards.
- Add or update tests when you change public behavior. Align test style and coverage with the tech stack docs.

## Notes during implementation
- During implementation of a feature or fix, refer to the relevant topic folder in docs/topics/{feature}/ for context, decisions, and requirements
- Take notes on any important insights, decisions, or changes made during the implementation processi in the memory/ folder within the feature topic (e.g., docs/topics/{feature}/memory/agent.memory.md).

If any contradiction arises, prioritize the specific instruction files and the tech-stack documents over this generic guide.
