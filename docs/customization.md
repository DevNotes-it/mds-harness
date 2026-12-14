# Customization

MDS Harness ships defaults — commands, agents, skills, and `AGENTS.md`. You can
override any of them without editing the harness. Customizations live in your
team data and survive `/mds-update`.

## Precedence

At runtime the most specific layer wins:

1. **Repo-specific** — `repos-data/<repo>/`, applied when working inside that
   repository.
2. **Project customization** — `customizations/`, at the same relative path as
   the harness default it replaces.
3. **Harness default** — the file shipped by MDS Harness.

A customization replaces the harness default at the same relative path. The
layers are disjoint at the file level, so an update never corrupts a
customization.

## Where to put customizations

| Layer | Location | Scope |
|---|---|---|
| Project-wide | `customizations/` | every repository in the workspace |
| Repo-specific | `repos-data/<repo>/` | only that repository |

Mirror the harness path. A harness command at `.agents/commands/mds-sync.md` is
customized by `customizations/commands/mds-sync.md`.

Both locations are team data: committed to your team harness repo and never
touched by `/mds-update` (they are excluded paths in `update-manifest.yaml`).

## The effective set

The install materializes the **effective set** — the harness defaults with your
project customizations overlaid — into the workspace `.agents/`, and wires each
selected ADE to it. Customizations take effect because the ADEs read `.agents/`,
never the raw harness.

Do not edit the copies in `.agents/` directly; they are overwritten on the next
materialization. Change `customizations/` instead, then rerun the install's
default-setup step (or `/mds-update`).

## Self-improvement

When a session reveals a gap in an installed skill, improve a copy — never the
harness file in place:

1. Copy the skill into `customizations/selfimprovements/<skill>/`.
2. Improve the copy.
3. Then **promote** it into `customizations/` (shared with the team),
   **contribute it upstream** (a PR/MR to `harness.source_repository`), or
   **discard** it.

The flow is the `self-improvement` skill.

## Updates and customizations

`/mds-update` replaces managed harness paths and preserves customizations.
Before applying, a conflict check reports customizations that overlap files the
new release changed:

- **masked** — your customization overrides a file the release changed.
- **adopted** — upstream now ships your change; retire the customization.
- **orphaned** — the release removed the file.
- **added_by_release** — the release added a file at your customization's path.

For each, keep, retire, or rework.
