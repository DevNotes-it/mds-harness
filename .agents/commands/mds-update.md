---
name: mds-update
description: "Update the MDS Harness release: move .mds-harness to a specific version, a branch, or the latest from the canonical source, record the version change in config, then re-run the install steps."
---

Update MDS Harness in the current project.

**Argument:** an optional version tag or branch name. With no argument, update to the latest release.

1. Confirm `.mds-harness` exists in the project root and `.mds-harness/config.yaml` is readable. If either is missing, tell the developer to install first (attach `install.md` and prompt "install mds harness"), then stop.
2. Read `harness.version` (the current version) and `harness.source_repository` (the canonical upstream) from the config. Record the current ref: `git -C .mds-harness describe --tags --always`.
3. Resolve the target ref: the argument (version tag or branch), or with no argument the latest release (the newest tag on `source_repository`; the default branch if there are no tags). Fetch first so the target is current: `git -C .mds-harness fetch --tags <source_repository>`.
4. Show the developer the current version, the target, and the exact commands you will run, and ask for approval. If `.mds-harness` has uncommitted changes, report them and stop rather than discarding work.
5. On approval, check out the target ref: `git -C .mds-harness checkout <ref>`.
6. Update the `harness` block in `.mds-harness/config.yaml`, preserving everything else:
   - `previous_version`: the current `version` (before this update).
   - `version`: the new target (tag or branch).
   - `updated`: today's date (`YYYY-MM-DD`).
7. Re-run the install steps from `.mds-harness/install/steps.yaml` to reconcile links and verify. The run is idempotent: correct links are kept, conflicts are reported, nothing is overwritten.
8. Offer to commit the config change and push it to the team repository (`.mds-harness` `origin`), with the developer's approval. Never push to the upstream source repository.
9. Report the version before → after, the update date, the links reconciled, the verify result, and any conflicts left for the developer.