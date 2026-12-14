# Configuration

Two files control an installed workspace: a shared team config and a local
developer config.

## `.mds-harness/config.yaml` — team, committed

Created from `config.example.yaml` at install. One workspace can hold several
projects, and a repository can belong to several projects.

### `harness` block

| Field | Meaning |
|---|---|
| `source_repository` | Canonical upstream the releases come from. |
| `version` | The release installed in `.mds-harness`. |
| `previous_version` | Version before the last `/mds-update`. |
| `updated` | Date of the last install or update. |

### `projects` list

| Field | Meaning |
|---|---|
| `id` | Stable id referenced by repositories. |
| `name` | Display name. |
| `description` | What the project is. |
| `docs.repository` / `docs.path` | Where this project's docs live. |

### `repositories` list

| Field | Meaning |
|---|---|
| `url` | Clone URL. |
| `common_name` | Short name used in conversation. |
| `directory` | Path relative to the project root; may include subfolders to group repositories (e.g. `backend/api`). |
| `default_branch` | The remote's default branch. |
| `platform` | `github` or `gitlab` (confirmed, not guessed). |
| `projects` | Ids of the projects this repo belongs to. |
| `docs` | Where this repo's ADR / PRD / PDR / architecture / architecture-revisions live (optional). |

Repositories are registered and cloned by the `workspace-setup` install step;
`/mds-sync` reconciles the config with the disk afterwards, and
`/mds-project-create` / `/mds-project-edit` manage the project assignments.

### Per-repo documentation locations

Each repo's `docs` block maps a document type to a path. There is **no global
assumption** — locations differ per repo, especially for brownfield projects.

```yaml
docs:
  repository: api-docs              # optional: common_name of a registered repo holding the docs
  adr: docs/adr/                    # path within that repo (this repo's directory if repository is unset)
  prd: docs/prd/
  pdr: docs/pdr/
  architecture: docs/architecture/
  architecture_revisions: docs/architecture/revisions/
```

A location left unset is **unknown**. On first use the Coordinator discovers
it: it scans the repo for existing docs of that type (e.g. `**/adr/`,
`**/architecture/`, `docs/`, `doc/`), suggests a location (an existing folder
first, then a common convention, then asks the developer), confirms it, and
records the answer in `config.yaml` (propose → approve → write). It never
assumes a location.

Planning artifacts (task definitions, implementation plans, epic summaries,
meeting notes, user stories, spike findings) are a different matter: they live
under `sdlc/` in the team harness repository, not in a code repo.

## `.mds-user-config.yaml` — developer, local

Holds personal preferences; never commit it. It stores the ADE selection and
the developer identity:

```yaml
ade:
  selected: [opencode, claude-code]
developer:
  name: <name and surname>   # the task owner match key
  email: <git email>         # for commits
  handle: <optional>
```

`selected: []` means no ADEs (only the shared effective set is materialized, no
ADE wiring). A task's
`owner` is its owner's name and surname — "my tasks" queries match it against
`developer.name` (an email is not used as the owner key: several emails can
be attached to one account). Keep the file out of version control via
`.git/info/exclude`.
