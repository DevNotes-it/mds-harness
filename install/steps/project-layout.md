# Project layout

This step explains the layout the installation produces and records where things live. It performs no writes of its own.

## Layout

```text
<project-root>/
  .mds-harness/                     # the MDS Harness release (this repository, pinned to a tag)
  .mds-user-config.yaml     # local developer preferences (ADE selection + identity); never shared
  AGENTS.md                 # link to .mds-harness/.agents/AGENTS.md
  .agents/                  # real directory with links into .mds-harness/.agents
  .claude/ .github/ .opencode/ .cursor/   # ADE-specific links, only for selected ADEs
  <group folders>/          # optional subfolders that group repositories
    <repository>/           # a repository, at its `directory` path (e.g. backend/api)
```

Repositories are not required to sit flat at the root. Each lives at the
`directory` path set in `config.yaml`, which may include subfolders
(`backend/api`, `frontend/web`) to keep the root clean when a workspace holds
many repositories or serves several projects from one team harness repo.

## Configuration files

| File | Owner | Purpose | Created by |
|---|---|---|---|
| `.mds-harness/config.yaml` | Team | Lists the `projects` and the project repositories (`url`, `common_name`, `directory`, `default_branch`, `platform`, `projects`) and the `harness` source/version block | [Retarget the team repository](retarget-repository.md) creates it at first install; [Workspace setup](workspace-setup.md) registers and clones repositories; `/mds-sync` reconciles later |
| `.mds-user-config.yaml` | Developer (local) | ADE selection + developer identity (name, git email, optional handle) | [Choose ADEs](choose-ades.md) + [Capture developer identity](capture-identity.md) |

`.mds-user-config.yaml` is personal: keep it out of version control by adding it to the repository-local Git exclude (`.git/info/exclude`) when the project root is a Git repository. Never store personal preferences in `.mds-harness/config.yaml`.

## Repository configuration

`.mds-harness/config.yaml` starts from [`.mds-harness/config.example.yaml`](../../config.example.yaml). Each entry describes one repository the project works with:

```yaml
repositories:
  - url: git@github.com:Team/api.git
    common_name: api              # short name used in conversation
    directory: backend/api        # path relative to the project root (subfolders allowed)
    default_branch: main          # the remote's default branch
    platform: github              # github | gitlab (confirmed, not guessed)
    projects: [backend]           # projects this repository belongs to
```

The [Workspace setup](workspace-setup.md) step registers repositories found on disk and clones configured ones to their `directory` paths. After installation, `/mds-sync` keeps the config and the disk in sync, and `/mds-project-create` / `/mds-project-edit` manage projects.