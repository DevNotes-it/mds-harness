---
applyTo: "**/apps/api/**,**/packages/**"
---
# QA Instructions – Backend (generic)

This file is intentionally minimal. Defer to the coding standards and backend tech stack docs for detailed quality expectations.

Source of truth:
- Coding standards and conventions: `../../docs/tech-stack/general.md`
- Backend tech stack and conventions: `../../docs/tech-stack/be.md`

QA expectations:
- Validate API contracts align with the documented schemas (e.g., OpenAPI/Swagger where applicable).
- Cover happy paths and key edge cases, including retries and error mapping defined in the tech stack docs.
- Verify data integrity, security boundaries, and performance characteristics per the backend standards.

If any guidance conflicts, prioritize the tech-stack documents over this generic file.
