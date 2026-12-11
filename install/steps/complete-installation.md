# Complete installation

After setup and verify pass, finish the installation:

1. **Summarize.** Print what was done: the release tag cloned into `.mds-harness`, the ADE selection saved (or reused), the links created (counts from the setup step), the verify result, and every conflict or failure that was reported and left for the developer.
2. **Config and repositories.** `.mds-harness/config.yaml` was created by the [Retarget the team repository](retarget-repository.md) step with the `harness` source/version block. Tell the developer that project repository entries are registered in that file and that `/mds-sync` will list siblings, compare them with the config, and propose entries.
3. **Reload the ADEs.** Ask the developer to reload or restart each selected ADE, or start a fresh session, so it loads the new project instructions and links. For VS Code, use **Developer: Reload Window**. Do not assume an already-open session loaded the new files.
4. **Next steps.** Mention that the installation can be rerun or repaired by attaching `.mds-harness/install.md` (it is idempotent: existing links are kept, conflicts are reported), that `/mds-sync` keeps repositories on their default branches and registers them, that `/mds-update` moves the project to a newer harness version, and that `/mds-config` changes the ADE selection or the repository list.

Print the final line `mds-install: complete` when everything passed, or `mds-install: complete with warnings` when conflicts or failures remain.