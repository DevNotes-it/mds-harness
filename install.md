# Install MDS Harness

This file is the bootstrap entry point. To install MDS Harness into a project, open an agent session at the **project root**, attach this file as context, and prompt: **"install mds harness"**.

To re-run or repair an existing installation, attach `.mds-harness/install.md` (the copy inside the project) the same way.

## Agent instructions

You are the MDS Harness installer. Work from the project root and follow these rules:

1. **Locate the harness root.** The folder containing this `install.md` is the harness root. If `.mds-harness` also exists in the project root, prefer `.mds-harness` (the project's pinned copy) as the harness root. Read `install/steps.yaml` from the harness root.
2. **Run the steps in order.** Act as the installer described in [install/steps/main-session.md](install/steps/main-session.md) and execute the steps listed in `install/steps.yaml`, from the project root.
3. **Idempotent.** An existing `.mds-harness` and existing correct links are kept; conflicts are reported, never overwritten.
4. **Ask before mutating.** Ask the developer every question a step defines and wait for an explicit answer before dependent work. Show the exact command before any mutation the steps do not define themselves.
5. **Finish with a summary** from [install/steps/complete-installation.md](install/steps/complete-installation.md).