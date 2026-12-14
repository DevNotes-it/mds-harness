# Workspace layout

After installation, the project root looks like this:

```text
<project-root>/
  .mds-harness/                 # the MDS Harness release (origin = team repo, on main)
  .mds-user-config.yaml         # local ADE selection + developer identity (never committed)
  AGENTS.md                     # link to .mds-harness/.agents/AGENTS.md
  .agents/                      # real directory with links into .mds-harness/.agents
  .claude/ .github/ .opencode/ .cursor/   # ADE-specific links, only for selected ADEs
  <group folders>/              # optional subfolders that group repositories
    <repository>/               # a repository, at its `directory` path (e.g. backend/api)
```

Repositories are not required to sit flat at the root. Each one lives at the
`directory` path set in `.mds-harness/config.yaml`, which may include subfolders
(`backend/api`, `frontend/web`). Grouping repositories into subfolders keeps the
root clean when a workspace holds many repositories or serves several projects
from one team harness repo.

## The links

`.agents/` is a real directory whose entries are links into
`.mds-harness/.agents/`. Do not replace a link with a real file or change a
target by hand — rerun the install, `/mds-sync`, or `/mds-update` to reconcile.

| Link | Target | Created for |
|---|---|---|
| `AGENTS.md` | `.mds-harness/.agents/AGENTS.md` | always |
| `.agents/AGENTS.md` | `../.mds-harness/.agents/AGENTS.md` | always |
| `.agents/commands` | `../.mds-harness/.agents/commands` | always |
| `.claude/commands` | `../.mds-harness/.agents/commands` | `claude-code` |
| `.opencode/commands` | `../.mds-harness/.agents/commands` | `opencode` |
| `.github/prompts/<name>.prompt.md` | `../../.mds-harness/.agents/commands/<name>.md` | `vscode` |
| `.cursor/skills/<name>/SKILL.md` | `../../../.mds-harness/.agents/commands/<name>.md` | `cursor` |

`copilot-cli` and `omp` read `AGENTS.md` and `.agents/` directly; no links.

## Where things live

| File | Owner | Purpose |
|---|---|---|
| `.mds-harness/config.yaml` | Team | Repositories + the `harness` source/version block. |
| `.mds-user-config.yaml` | Developer | ADE selection + developer identity; never committed. |
