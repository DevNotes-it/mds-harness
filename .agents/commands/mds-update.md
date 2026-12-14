---
name: mds-update
description: "Update the MDS Harness release: move .mds-harness to a version or the latest from the canonical source via the manifest-driven update tool, record the version change in config, then re-run the install steps."
---

Update MDS Harness in the current project. The mechanics are a deterministic
tool (`.mds-harness/.agents/tools/update/mds_update.py`); you keep the judgment:
resolve the target, get approval, handle conflicts, commit + PR/MR. The update
replaces only managed harness paths — team data (`config.yaml`, `sdlc/`,
`customizations/`, `repos-data/`) is preserved by the manifest.

**Argument:** an optional version tag. With no argument, update to the latest
release (the newest tag on `harness.source_repository`).

1. Confirm `.mds-harness` exists and `.mds-harness/config.yaml` is readable. If
   either is missing, tell the developer to install first (attach `install.md`
   and prompt "install mds harness"), then stop.
2. Resolve the target: the argument, or the newest tag on
   `harness.source_repository` (`git -C .mds-harness ls-remote --tags <url>`).
   If `.mds-harness` has uncommitted changes (`git -C .mds-harness status
   --porcelain`), report them and stop rather than discarding work.
3. **Dry run.** Run `python3 .mds-harness/.agents/tools/update/mds_update.py
   --harness .mds-harness plan --version <target>`. Show the developer the
   report: current → target, the managed paths that will be replaced, the team
   data preserved, and the `harness.version` / `previous_version` / `updated`
   the config will get. Ask for approval.
4. **Apply.** On approval, run `python3 .mds-harness/.agents/tools/update/
   mds_update.py --harness .mds-harness apply --version <target> --backup
   .mds-harness/.backup/<target>`. The tool stages the release into
   `.versions/<target>`, backs up the managed paths, replaces them from the
   release, bumps the version in `config.yaml`, and verifies. Read the report:
   if any verify fails, stop, show the report, and point to the backup for
   recovery — do not continue.
5. Re-run the install steps from `.mds-harness/install/steps.yaml` to reconcile
   links and verify. The run is idempotent: correct links are kept, conflicts
   are reported, nothing is overwritten.
6. Commit the change on a branch (`chore(mds-harness): update to <target>`),
   open a PR/MR to the team repository's `main`, and ask the developer to merge.
   After merge confirmation, fast-forward `main`. Never push to the upstream
   source repository.
7. Report the version before → after, the backup location, the links
   reconciled, the verify result, and the PR/MR.
