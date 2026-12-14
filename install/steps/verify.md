# Verify

From the project root, verify the customization materialization and every link
the installation creates. Verify changes nothing. The mechanics are the same
deterministic tool used by [Default setup](default-setup.md), in `--verify`
mode; you keep the judgment: read the report and fix what it reports.

Verify takes the ADE selection from `--tools` when set; otherwise read
`ade.selected` from `.mds-user-config.yaml` and pass it. An empty selection
means no ADEs are checked.

## What it checks

- `.agents/` is a real directory (not a symlink, not missing).
- Every file in the effective set exists under `.agents/` with content matching
  its winning source (a customization's file wins over the harness default).
- The project-root `AGENTS.md` links to `.agents/AGENTS.md` (when an
  `AGENTS.md` is in the effective set).
- Each selected ADE's links point at the workspace effective set:
  `claude-code`/`opencode` → `../.agents/commands`; `vscode` →
  `.github/prompts/<name>.prompt.md` → `../../.agents/commands/<name>.md`;
  `cursor` → `.cursor/skills/<name>/SKILL.md` → `../../../.agents/commands/<name>.md`.
  Links of ADEs that are not selected are not checked.

## Run

```sh
python3 .mds-harness/.agents/tools/customize/mds_customize.py \
  --harness .mds-harness --workspace . \
  --tools opencode,claude-code --verify
```

On success it prints `Effective set and selected ADE links OK` and exits `0`.
On failure it prints `mds-verify: <n> problem(s)` and each problem on stderr,
then exits `1`.

## Fix and re-verify

If verify fails, fix the reported problems and verify again before continuing:

- A missing or wrong file → re-run [Default setup](default-setup.md) (it
  refreshes the effective set idempotently).
- A missing or wrong link → re-run [Default setup](default-setup.md) with the
  same `--tools` selection.
- An unmanaged file blocking a directory → resolve the conflict by hand (move
  the file aside or remove it), then re-run Default setup.
- `.agents/` is a symlink → ask the developer, then remove the symlink so the
  copy model can create a real directory.
