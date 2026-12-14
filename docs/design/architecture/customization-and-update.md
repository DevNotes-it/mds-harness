# Customization and update architecture

How MDS Harness customizations are stored, how they win at runtime, and how
`/mds-update` applies a new release without destroying team data. Full
rationale: requirements §6, §9, §10 (`.memory/main-features-requirements.md`).

## The two-layer storage model

Harness content and team data never mix:

| Layer | Lives in | Owned by | Touched by update |
|---|---|---|---|
| Harness content | managed paths (`.agents/`, `install/`, `docs/`, `templates/`, …) | the release | replaced |
| Team data | excluded paths (`config.yaml`, `customizations/`, `repos-data/`, …) | the team | preserved |

The split is recorded in `update-manifest.yaml`: `managed_paths` is the
overwrite allowlist; everything not listed there is preserved, and
`excluded_paths` is an explicit never-touch list. Managed and excluded are
disjoint, so there are no file-level merge conflicts.

## Customization precedence

At runtime the most specific layer wins (Q3, resolved 2026-12-14):

1. **Repo-specific** — `repos-data/<repo>/`
2. **Project customization** — `customizations/`
3. **Harness default** — the managed file

A customization replaces the harness default at the same relative path. Because
customizations live in excluded paths and defaults in managed paths, the layers
are disjoint at the file level: an update replaces defaults, customizations
survive, and neither can clobber the other.

## Self-improvement

The flow is the `self-improvement` skill
(`.agents/skills/self-improvement/SKILL.md`) — the source of truth. An agent
that notices a skill gap copies the skill into `customizations/selfimprovements/`
(staging) and improves the copy — never the harness file in place. The developer
then promotes it (into `customizations/`), contributes it upstream (PR/MR to
`harness.source_repository`), or discards it. Staging keeps `/mds-update` clean:
harness files are never edited in place.

## The update flow (manifest model, not git merge)

`/mds-update` is driven by `update-manifest.yaml` + a staged copy:

1. Keep team `main` clean and in sync with `origin/main`; read `source_repository`
   + `version` from `config.yaml` (never infer from `origin`).
2. Stage the target release into `.versions/<version>` (clone the tag; validate
   the manifest).
3. Back up every existing managed path into `.backup/<version>/<timestamp>/`
   (ignored, never committed).
4. Replace managed paths from the staged release; update `harness.version` in
   `config.yaml` and record the prior version in `harness.previous_version` +
   `harness.updated`.
5. Re-run the setup: re-apply the customization hierarchy (copy the effective
   set into each ADE read dir) and reconcile links.
6. Verify managed paths match the release; excluded paths and remotes unchanged.
7. Commit on a branch (`chore(mds-harness): update to <version>`), open a PR/MR,
   wait for merge confirmation, then fast-forward `main`.

Why not git merge: managed and excluded are disjoint, so team data is never at
risk and there are no data-file conflicts. The release lands through a reviewed
PR, like any other team change.

## Tooling split

Mechanics belong to a deterministic tool, judgment to the agent (avoid token
burn):

- **Update tool** (`.agents/tools/update/`, Python — ADR 0001): `plan --version
  <v>` (validate + dry-run report, `--json`), `conflicts --version <v>` (stage
  the release and report which customizations overlap files it changed: masked
  / adopted / orphaned / added_by_release / unchanged), and `apply --version <v>
  --backup <dir>` (stage → backup → replace → bump version → verify; structured
  report).
- **Customize tool** (`.agents/tools/customize/`, Python): `mds_customize.py`
  materializes the effective set (project customization > harness default) into
  `.agents/` and wires the selected ADEs; `--verify` re-checks it. Repo-specific
  customizations (`repos-data/<repo>/`) stay a per-repo read-time overlay.
- **Agent**: read config + git state, get approval, handle conflicts/edge
  cases, commit + PR/MR, talk to the developer.

The tool stores the current and previous version in `config.yaml`
(`harness.version` / `harness.previous_version` / `harness.updated`) on every
apply.
