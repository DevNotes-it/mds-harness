# Choose ADEs

An ADE (agent development environment) is a tool the developer uses to work with agents in this project: `opencode`, `claude-code`, `copilot-cli`, `vscode`, `cursor`, or `omp`. This step asks which ADEs to configure and saves the choice for later runs.

## The question

Ask the developer which ADEs to configure. Allow multiple choices or none. Offer the list:

- `opencode`
- `claude-code`
- `copilot-cli`
- `vscode`
- `cursor`
- `omp`

Wait for an explicit answer. An empty or unclear answer is unanswered; ask again. "None" is a valid answer and means only the shared effective set is materialized (no ADE wiring).

## Reuse a saved choice

Before asking, read `.mds-user-config.yaml` in the project root. If it holds a valid `ade.selected` list (including `selected: []` for none), reuse it without asking and report the saved choice. Validate every id against the list above; an unknown id makes the saved choice invalid. If the file or the mapping is missing or invalid, ask the question. If the existing YAML is malformed, never overwrite it: ask anyway, use the new answers, skip saving, and report that `.mds-user-config.yaml` needs repair.

## Save the choice

After new answers, save them as `ade.selected` in `.mds-user-config.yaml`, preserving unrelated keys:

```yaml
ade:
  selected: [opencode, claude-code]
```

Write `selected: []` when the developer chose none. Keep the file local: when the project root is a Git repository, add `.mds-user-config.yaml` to `.git/info/exclude` if it is not already listed. If saving fails (for example the YAML is malformed), skip saving, report it, and continue with the current answers.

The saved selection is read by [Default setup](default-setup.md), [Verify](verify.md), and later `/mds-sync` and `/mds-update` runs, so they configure exactly the ADEs the developer chose.