# Customizations

Project-wide customizations that override MDS Harness defaults. Put templates,
agent definitions, and skills here. Everything in this directory is team data:
it is committed to your team harness repo and never touched by `/mds-update`
(it is an excluded path in `update-manifest.yaml`).

## Precedence

At runtime the most specific wins:

1. **Repo-specific** — a repository's own customization under `repos-data/<repo>/`.
2. **Project customization** — a file in this directory, at the same relative
   path as the harness default it replaces.
3. **Harness default** — the file shipped by MDS Harness.

A customization replaces the harness default at the same relative path. The
three layers are disjoint at the file level, so there are no merge conflicts:
the update replaces managed harness files, and this directory is preserved.

## Layout

- `customizations/` — project-wide templates, agents, and skills.
- `customizations/selfimprovements/` — staging for agent-proposed fixes (see
  its README).

Installation copies the effective set into each ADE's read directory so
customizations are loaded without overfilling startup context.
