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

Repositories are registered and cloned by the `workspace-setup` install step;
`/mds-sync` reconciles the config with the disk afterwards, and
`/mds-project-create` / `/mds-project-edit` manage the project assignments.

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

`selected: []` means no ADEs (only the shared links are created). A task's
`owner` is its owner's name and surname — "my tasks" queries match it against
`developer.name` (an email is not used as the owner key: several emails can
be attached to one account). Keep the file out of version control via
`.git/info/exclude`.
