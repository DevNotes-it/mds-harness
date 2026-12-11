---
name: mds-sync
description: "Check workspace health and sync: keep every repository (including .mds-harness) on its default branch, clean and up to date, reconcile install links, and register repositories from config."
---

Sync the MDS Harness workspace. All real work happens in worktrees, so the main checkouts must stay pristine: on their default branch, clean, and up to date.

1. Confirm `.mds-harness` exists in the project root. If it does not, tell the developer to install first (attach `install.md` and prompt "install mds harness"), then stop.
2. **Sync repositories.** For `.mds-harness` and every repository in `.mds-harness/config.yaml`:
   - Confirm the checkout is clean (`git status --porcelain` empty). If dirty, report it and skip the pull — never discard changes.
   - Confirm it is on its default branch: `.mds-harness` on `main` (or its origin's default branch); project repositories on `default_branch` from the config. If on another branch and clean, switch to the default branch.
   - Pull with fast-forward only: `git pull --ff-only`. If the branch is behind, this updates it; if it has diverged (local commits), report and skip — never rebase or force.
   - Never change remotes here. `.mds-harness` `origin` is the team repository; project repositories keep their configured `url`.
3. **Reconcile links.** Re-run `install/steps/default-setup.md` and `install/steps/verify.md` with the saved ADE selection so the links match: correct links are kept, missing ones are created, conflicts are reported, nothing is overwritten.
4. **Register repositories.** List sibling folders in the project root that are git repositories but not in the config; propose entries (`url`, `common_name`, `directory`, `default_branch`) for the developer's approval before writing, preserving existing comments and order. For configured repositories whose `directory` is missing, offer to clone them (show the exact command first).
5. Report per repository: synced / already up to date / skipped (dirty, diverged, or not on the default branch), then the link results, the repositories registered or cloned, and any issues left for the developer.