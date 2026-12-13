---
name: mds-project-edit
description: "Edit a project in .mds-harness/config.yaml: rename, change the description or docs location, or add and remove repository membership."
---

Edit an existing project.

1. Confirm `.mds-harness/config.yaml` is readable. If it is missing, tell the developer to run the workspace setup first (re-run the install: attach `install.md`); then stop.
2. List the projects (`id`, `name`, repository count) and ask which one to edit.
3. Ask what to change: `name`, `description`, the `docs` location, or repository membership.
4. For membership: show the project's current repositories; ask which to add (from the registered repositories, with folder-structure suggestions) or remove. Removing a reference never deletes a repository or its folder.
5. Removing a whole project requires explicit confirmation; it never deletes repositories or folders.
6. Show the exact YAML change and ask for approval before writing. Preserve existing comments and order.
7. Validate: ids are unique, every `projects` reference resolves to an existing project id, and the file parses.
8. Offer to commit the config change to the team repository (`.mds-harness`); never push without approval.
9. Report what changed.
