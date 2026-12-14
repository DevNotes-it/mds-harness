---
name: mds-project-create
description: "Create a project in .mds-harness/config.yaml and assign registered repositories to it, suggesting groupings from the folder structure."
---

Create a project and assign repositories to it.

1. Confirm `.mds-harness/config.yaml` is readable. If it is missing or has no `projects` list, tell the developer to run the workspace setup first (re-run the install: attach `install.md`); then stop.
2. Read the current `projects` and `repositories`. Propose a new `id` that does not collide; ask for the `id` (stable, lowercase kebab), the `name`, and the `description` — one question at a time.
3. Ask which registered repositories belong to the project. Suggest groupings from the existing folder structure and `directory` paths (e.g. everything under `backend/` for a backend project) to speed up the answer; the developer confirms or edits. A repository can belong to several projects.
4. If a needed repository is not registered yet, register it first: `url`, `common_name`, `directory`, `default_branch`, and `platform` (ask; a host-based suggestion is never applied without confirmation).
5. Show the exact YAML change (the new project entry and the repositories' `projects` references) and ask for approval before writing. Preserve existing comments and order.
6. Validate: ids are unique, every `projects` reference resolves to an existing project id, and the file parses.
7. Offer to commit the config change to the team repository (`.mds-harness`); never push without approval.
8. Report the project, its repositories, and anything left for the developer.
