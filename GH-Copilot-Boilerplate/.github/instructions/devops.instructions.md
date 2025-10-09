---
applyTo: "**"
---
# DevOps Instructions (generic)

This file is intentionally minimal. Defer to the repository’s DevOps and platform standards defined in the tech stack and operations docs. Avoid duplicating specifics here.

Source of truth:
- Coding standards and conventions: `../../docs/tech-stack/general.md`
- Backend tech stack and conventions (services, observability expectations): `../../docs/tech-stack/be.md`
- Frontend tech stack and conventions (build/test expectations): `../../docs/tech-stack/fe.md`

Repository artifacts (for navigation only):
- `infrastructure/` — central infra directory (env-specific configs, Helm charts, Argo CD manifests, Dockerfiles, docker-compose.yml)

Expectations:
- Follow GitOps and CI/CD practices defined in the standards, including image build, security, and deployment policies.
- Configure health probes, metrics, and structured logging per the standards and app capabilities.
- Keep environment-specific configuration (e.g., `infrastructure/envs/{local,stage,prod}`) in versioned values/config files; treat secrets appropriately per org policy.

Notes:
- The `infrastructure/` directory is intended to be the single source for infra artifacts and will be the target for Argo CD linking for deployments.

If any guidance conflicts, prioritize the tech-stack documents and platform standards over this generic file.
