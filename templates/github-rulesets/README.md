# GitHub rulesets

Reusable GitHub ruleset templates for repos that use MDS Harness.

Import: **Settings → Rules → Rulesets → Import a ruleset**, then paste the JSON.

## protect-main-prs-only.json

- Blocks direct pushes to `main` — every change must arrive through a PR.
- Empty bypass list: applies to everyone, including admins and the owner.
- Blocks branch deletion and force pushes.
- `required_approving_review_count: 0` — solo-maintainer friendly (GitHub forbids approving your own PR). Raise it when a second maintainer joins.
- Targets `refs/heads/main`. If the default branch is renamed, update `conditions.ref_name.include`.

## Notes

- These are templates for repository owners, not files the harness installs into projects.
- Editing a ruleset in the GitHub UI does not sync back here. To change a template: copy the file, edit, re-import.
- Add new rulesets as separate files with a descriptive name.
