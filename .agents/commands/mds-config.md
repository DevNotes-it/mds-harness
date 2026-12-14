---
name: mds-config
description: "Change MDS Harness settings: the local ADE selection in .mds-user-config.yaml, or the team repository list and per-repo docs locations in .mds-harness/config.yaml, then re-run setup and verify for the change."
---

Change MDS Harness configuration in the current project.

1. Ask the developer which setting to change:
   - **ADE selection** — `.mds-user-config.yaml` (local, never committed): which ADEs are configured (`opencode`, `claude-code`, `copilot-cli`, `vscode`, `cursor`, `omp`).
   - **Repository list** — `.mds-harness/config.yaml` (team): the repositories registered for the project.
   - **Per-repo docs locations** — `.mds-harness/config.yaml` (team): where a repository's ADR / PRD / PDR / architecture / architecture-revisions live (its `docs` block).
2. **ADE selection:** read the current `ade.selected` from `.mds-user-config.yaml`, ask what to add or remove, wait for an explicit answer, and write the new list back, preserving unrelated keys. Keep the file local: add `.mds-user-config.yaml` to `.git/info/exclude` when the project root is a Git repository and it is not already listed.
3. **Repository list:** show the current entries, ask what to add or change, propose the YAML entries for approval before writing, and preserve existing comments and order. If `.mds-harness/config.yaml` is missing and the developer wants to add repositories, create it from `config.example.yaml` first.
4. **Per-repo docs locations:** pick a repository, show its current `docs` block, and ask which document type's location to set or change. Offer to scan the repository for existing docs of that type to seed the answer (an existing folder first); propose the YAML for approval before writing and preserve existing comments and order. An unset location means "unknown" — never write a guessed path.
5. After an ADE change, re-run `install/steps/default-setup.md` and `install/steps/verify.md` so the effective set and ADE wiring match the new selection. A repository-list or docs-location change does not affect the materialization; just confirm the file parses.
6. Report what changed and the verify result.