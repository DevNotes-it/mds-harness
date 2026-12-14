---
name: mds-sync
description: "Check workspace health and sync: keep every repository on its default branch, clean and up to date, reconcile the install, register cloned repositories, and reconcile config with the on-disk structure."
---

Sync the MDS Harness workspace. All real work happens in worktrees, so the main checkouts must stay pristine: on their default branch, clean, and up to date.

1. Confirm `.mds-harness` exists in the project root. If it does not, tell the developer to install first (attach `install.md` and prompt "install mds harness"), then stop.
2. **Sync repositories.** For `.mds-harness` and every repository in `.mds-harness/config.yaml`:
   - Confirm the checkout is clean (`git status --porcelain` empty). If dirty, report it and skip the pull — never discard changes.
   - Confirm it is on its default branch: `.mds-harness` on `main` (or its origin's default branch); project repositories on `default_branch` from the config. If on another branch and clean, switch to the default branch.
   - Pull with fast-forward only: `git pull --ff-only`. If the branch is behind, this updates it; if it has diverged (local commits), report and skip — never rebase or force.
   - Never change remotes here. `.mds-harness` `origin` is the team repository; project repositories keep their configured `url`.
3. **Reconcile the install.** Re-run `install/steps/default-setup.md` and `install/steps/verify.md` with the saved ADE selection so the effective set and ADE wiring match: the materialized set is refreshed, conflicts are reported, nothing unmanaged is overwritten.
4. **Register cloned repositories.** Scan the workspace for git repositories that are not in the config — at any depth, so repositories inside group subfolders are found (skip `.mds-harness/`, `node_modules/`, and other build/cache noise). For each, propose an entry (`url`, `common_name`, `directory` path, `default_branch`) for the developer's approval before writing, preserving existing comments and order. Ask each repository's **platform** (`github` / `gitlab`); if the remote URL's host indicates one, mention it as a suggestion but never set it without confirmation.
5. **Reconcile structure.** Compare `config.yaml` with the on-disk layout. If a configured repository's `directory` no longer matches where it lives (the developer reorganized folders), report the drift and offer to update `directory` to match disk, with approval. For configured repositories whose `directory` is missing from disk, offer to clone them (show the exact command first).
6. Report per repository: synced / already up to date / skipped (dirty, diverged, or not on the default branch), then the install-reconcile results, the repositories registered or cloned, the structure drift reconciled, and any issues left for the developer.