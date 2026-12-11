# Project layout

This step explains the layout the installation produces and records where things live. It performs no writes of its own.

## Layout

```text
<project-root>/
  .mds-harness/                     # the MDS Harness release (this repository, pinned to a tag)
  .mds-user-config.yaml     # local developer preferences (ADE selection); never shared
  AGENTS.md                 # link to .mds-harness/.agents/AGENTS.md
  .agents/                  # real directory with links into .mds-harness/.agents
  .claude/ .github/ .opencode/ .cursor/   # ADE-specific links, only for selected ADEs
  <repository folders>/     # the project's own repositories, siblings of .mds-harness
```

## Configuration files

| File | Owner | Purpose | Created by |
|---|---|---|---|
| `.mds-harness/config.yaml` | Team | Lists the project repositories (`url`, `common_name`, `directory`, `default_branch`) and the `harness` source/version block | [Retarget the team repository](retarget-repository.md) at install; repository entries are added later by `/mds-sync` |
| `.mds-user-config.yaml` | Developer (local) | ADE selection and other personal preferences | [Choose ADEs](choose-ades.md) |

`.mds-user-config.yaml` is personal: keep it out of version control by adding it to the repository-local Git exclude (`.git/info/exclude`) when the project root is a Git repository. Never store personal preferences in `.mds-harness/config.yaml`.

## Repository configuration

`.mds-harness/config.yaml` starts from [`.mds-harness/config.example.yaml`](../../config.example.yaml). Each entry describes one repository the project works with:

```yaml
repositories:
  - url: git@github.com:DevNotes-it/example.git
    common_name: example          # short name used in conversation
    directory: example            # folder next to .mds-harness
    default_branch: main          # the remote's default branch
```

During installation this step only explains the format. Entries are added later, when the developer or `/mds-sync` clones and registers repositories; installation itself never clones project repositories.