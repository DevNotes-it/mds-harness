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
| `directory` | Folder next to `.mds-harness`. |
| `default_branch` | The remote's default branch. |
| `platform` | `github` or `gitlab` (confirmed, not guessed). |
| `projects` | Ids of the projects this repo belongs to. |

## `.mds-user-config.yaml` — developer, local

Holds personal preferences; never commit it. It currently stores the ADE
selection:

```yaml
ade:
  selected: [opencode, claude-code]
```

`selected: []` means no ADEs (only the shared links are created). Keep the file
out of version control via `.git/info/exclude`.
