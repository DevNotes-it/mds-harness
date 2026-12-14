# Clone the pinned MDS Harness release

Use this step only when `.mds-harness` does not exist in the project root.

1. Ask the developer for the release tag to install (for example `v0.1.0`). Do not guess a tag. If the developer does not know one, list the remote tags with `git ls-remote --tags <url>` and let them pick.
2. Clone the pinned release into `.mds-harness`:

   ```sh
   git clone --branch <tag> git@github.com:DevNotes-it/mds-harness.git .mds-harness
   ```

3. This initial clone has the upstream MDS Harness repository as `origin` and a detached `HEAD` at the release tag. The next step ([Retarget the team repository](retarget-repository.md)) points `origin` at the team's repository, creates the config, and creates `main`. Never push to the upstream repository.
4. If `.mds-harness` already exists, skip this step and report `mds-install: clone-release skipped (.mds-harness already exists)`. Never pull, reset or overwrite an existing `.mds-harness` during installation; updates are a separate concern handled outside installation.