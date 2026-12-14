# Capture developer identity

This step records who the developer is in `.mds-user-config.yaml`. Task
definitions record their `owner` (the owner's name and surname); "my tasks"
queries match against this identity. The file is personal: never committed.

## Reuse a saved identity

Before asking, read `.mds-user-config.yaml` in the project root. If
`developer` holds a `name` and an `email`, reuse them without asking and
report the saved identity.

## Detect the git identity

Read the effective git identity from the project root (the project-local
config overrides the global one):

```sh
git config user.name
git config user.email
```

If both values are readable, offer them as the suggestion.

## Ask

Ask the developer to confirm or correct, one question at a time:

- `name` — the full name (name and surname); this is the task `owner` match key.
- `email` — the git email used for commits; confirm or correct it.
- `handle` — an optional short handle; "skip" is a valid answer.

If git identity cannot be detected, ask for the values instead of guessing.
The identity is optional: the developer may skip it. If skipped, report that
task ownership queries will not match "my" tasks until an identity is saved
(rerun this step, or edit `.mds-user-config.yaml`); continue — never block
the installation on it.

## Save

Write under `developer:` in `.mds-user-config.yaml`, preserving unrelated
keys. Follow the same file rules as [Choose ADEs](choose-ades.md): keep the
file out of version control via `.git/info/exclude` when the project root is
a Git repository; if the existing YAML is malformed, never overwrite it —
report that the file needs repair and skip saving.

```yaml
developer:
  name: <name and surname>   # the task owner match key
  email: <email>             # git email for commits
  handle: <handle>           # omit when skipped
```
