# Default setup

This step materializes the effective customization set into the workspace and
wires the ADE-specific directories for the selection saved by [Choose
ADEs](choose-ades.md). Run it from the project root.

The mechanics are a deterministic tool
(`.mds-harness/.agents/tools/customize/mds_customize.py`); you keep the
judgment: pass the saved ADE selection, read the report, and handle conflicts.

## What it does

The tool computes the **effective set** — for every `commands/`, `agents/`,
`skills/`, and `AGENTS.md` path the project customization (`customizations/`)
wins over the harness default (`.mds-harness/.agents/`) — and **copies** it into
the workspace `.agents/` as real files (not links). It then wires each selected
ADE's read directory to `.agents/` and links the project-root `AGENTS.md` to
`.agents/AGENTS.md`.

Precedence: project customization > harness default. Repo-specific
customizations under `repos-data/<repo>/` are a per-repo, read-time overlay and
are not part of this global materialization.

## Rules

- The tool never deletes a file it does not manage. If a top-level directory
  under `.agents/` holds an unmanaged file or is a regular file, the tool
  reports it as a `conflict`, leaves it in place, and skips everything under it.
- A conflict never stops the remaining work. The tool exits `2` when it leaves
  any conflict; report every conflict and resolve it by hand (move the user file
  aside or remove it) before continuing.
- If `.agents/` is itself a symlink, the tool refuses (the copy model needs a
  real directory); report it and ask the developer before changing anything.
- Re-running is idempotent: directories the tool already materialized are
  reused and refreshed, never treated as conflicts.

## Run

Pass the saved ADE selection as `--tools` (comma-separated). With no selection,
omit `--tools`. Use `--dry-run` to preview without changing anything.

```sh
python3 .mds-harness/.agents/tools/customize/mds_customize.py \
  --harness .mds-harness --workspace . \
  --tools opencode,claude-code
```

Read the report: the effective file count, which harness originals a
customization **overwrote**, which files a customization **added**, any
**conflicts left in place**, the ADE wiring results, and the **triggers**
materialized for the metrics-capture feature. Report the overwrites and
conflicts to the developer, then continue to [Verify](verify.md).

## Triggers (metrics capture)

The same run materializes the per-ADE metrics-capture triggers from
`triggers/`, gated by the ADE selection:

- `opencode` → `<workspace>/.opencode/plugins/mds-metrics/` (harness-owned
  directory; unmanaged content is a conflict and is never recursively removed).
- `omp` → `~/.omp/agent/extensions/mds-metrics.ts` (default user-level agent
  directory; a user-modified or symlinked destination is left in place).
- `claude-code` → adds this workspace's exact self-scoping `Stop` hook to
  `~/.claude/settings.json` (idempotent; other entries are never touched;
  invalid JSON or shapes are reported as a conflict and left in place).

Deselecting an ADE removes only an unmodified, harness-identical managed
trigger. Any symlink, user modification, or invalid settings shape is reported
as a conflict and left in place.

Triggers are thin invokers of `.agents/tools/metrics/mds_metrics.py`; all
capture logic lives in the tool. They re-check the tool path on every event,
so capture starts automatically once the tool is on `main` — no restart
needed.
