# Workspace layout

After installation, the project root looks like this:

```text
<project-root>/
  .mds-harness/                 # the MDS Harness release (origin = team repo, on main)
  .mds-user-config.yaml         # local ADE selection + developer identity (never committed)
  AGENTS.md                     # link to .agents/AGENTS.md
  .agents/                      # real dir: the materialized effective set (copies)
  .claude/ .github/ .opencode/ .cursor/   # ADE wiring to .agents/, only for selected ADEs
  <group folders>/              # optional subfolders that group repositories
    <repository>/               # a repository, at its `directory` path (e.g. backend/api)
```

Repositories are not required to sit flat at the root. Each one lives at the
`directory` path set in `.mds-harness/config.yaml`, which may include subfolders
(`backend/api`, `frontend/web`). Grouping repositories into subfolders keeps the
root clean when a workspace holds many repositories or serves several projects
from one team harness repo.

## The effective set

`.agents/` is a real directory holding the **materialized effective set**: real
copies of the harness `commands/`, `agents/`, `skills/`, and `AGENTS.md`, with
the project's customizations (`customizations/`) overriding the harness defaults
at the same relative path. The copy model is what makes customizations take
effect — the ADEs read `.agents/`, never the raw harness.

Do not edit the copies in place; they are overwritten on the next
materialization. To customize, put a file under `customizations/` (project-wide,
same relative path as the default it replaces) or `repos-data/<repo>/`
(per-repo, applied when working inside that repository), then rerun the
install's default-setup step (or `/mds-update`) to re-materialize.

The tool reports which harness originals a customization overwrote and which
files it added.

| Path | Created for | Points at |
|---|---|---|
| `AGENTS.md` | always | `.agents/AGENTS.md` |
| `.agents/` | always | the effective set (real files) |
| `.claude/commands` | `claude-code` | `../.agents/commands` |
| `.opencode/commands` | `opencode` | `../.agents/commands` |
| `.github/prompts/<name>.prompt.md` | `vscode` | `../../.agents/commands/<name>.md` |
| `.cursor/skills/<name>/SKILL.md` | `cursor` | `../../../.agents/commands/<name>.md` |

`copilot-cli` and `omp` read `AGENTS.md` and `.agents/` directly; no wiring.

## Where things live

| File | Owner | Purpose |
|---|---|---|
| `.mds-harness/config.yaml` | Team | Repositories + the `harness` source/version block. |
| `.mds-user-config.yaml` | Developer | ADE selection + developer identity; never committed. |
