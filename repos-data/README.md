# Repo data

Per-repository data, kept in the team harness repo and never touched by
`/mds-update` (an excluded path in `update-manifest.yaml`).

One subdirectory per repository — `repos-data/<repo>/` — holding:

- **Repo-specific customizations** — templates, agents, or skills for that
  repository. These take precedence over project-wide customizations and
  harness defaults (see `../customizations/README.md`).
- **Audit data** — records and data specific to that repository.

Use the repository's `common_name` (from `config.yaml`) as the subdirectory
name so the mapping is unambiguous.
