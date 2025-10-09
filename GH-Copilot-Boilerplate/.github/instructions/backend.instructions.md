---
applyTo: "**/apps/api/**,**/packages/**"
---
# Backend Developer Instructions (generic)

This file is intentionally minimal. Always defer to the repository coding standards and backend tech stack docs for authoritative guidance.

Source of truth:
- Coding standards and conventions: `../../docs/tech-stack/general.md`
- Backend tech stack and conventions: `../../docs/tech-stack/be.md`

Expectations when contributing to backend code:
- Follow the standards in the documents above for types, validation, error handling, security, testing, and observability.
- Prefer shared types/utilities from packages where available; keep modules cohesive and testable.
- Add/update tests when public behavior changes; keep API contracts in sync (OpenAPI/Swagger where applicable).

If any guidance conflicts, prioritize the tech-stack documents over this generic file.
