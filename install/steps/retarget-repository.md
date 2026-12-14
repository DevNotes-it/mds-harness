# Retarget the team repository during installation

Use this step only for a first install when `.mds-harness/config.yaml` is missing. If the config already exists, preserve the current remotes and skip this step.

This step points `.mds-harness` at the team's own MDS Harness repository, records the canonical upstream source and installed version in the config, and creates the team's `main` branch from the pinned release.

## 1. Ask for the team repository

Ask the developer for the URL of their team's clean (empty) MDS Harness Git repository. This is required — retargeting is not optional. Do not guess the URL. If the developer cannot provide a team repository URL, stop and tell them MDS Harness needs one to complete installation; do not proceed without it.

## 2. Verify the checkout

From the project root, confirm `.mds-harness` is clean and its `origin` matches the canonical source:

```sh
git -C .mds-harness status --short --branch
git -C .mds-harness remote -v
```

If there are local changes or an unexpected remote, stop and ask before changing anything.

## 3. Create the config

Create `.mds-harness/config.yaml` from `config.example.yaml`. Fill in:

- `harness.source_repository`: the canonical upstream URL (the clone's `origin`, e.g. `git@github.com:DevNotes-it/mds-harness.git`).
- `harness.version`: the exact installed release tag (the tag cloned in [clone-release](clone-release.md)).
- `harness.updated`: today's date (`YYYY-MM-DD`).
- `harness.previous_version`: leave empty (set by the first `/mds-update`).
- `repositories`: known project repository entries, or `[]` if none yet.

Keep the canonical source URL separate from the team's `origin`. Ask for missing values rather than inventing them.

## 4. Retarget origin

Verify the team repository is empty before retargeting — `git ls-remote` must succeed and return no refs; an error is not emptiness. Do not force-push or overwrite.

```sh
PROJECT_REMOTE='<team-repo-url>'
git ls-remote "$PROJECT_REMOTE"
git -C .mds-harness remote set-url origin "$PROJECT_REMOTE"
git -C .mds-harness remote set-url --push origin "$PROJECT_REMOTE"
git -C .mds-harness remote -v
```

Continue only when both fetch and push URLs for `origin` match the team repository and no push target points to the upstream source.

## 5. Create and push main

Cloning a tag leaves a detached `HEAD`. Create the team's `main` from the pinned release, commit the config, and push only to the verified team repository:

```sh
git -C .mds-harness switch --create main
git -C .mds-harness add config.yaml
git -C .mds-harness commit -m "Add MDS Harness project config"
git -C .mds-harness push --set-upstream origin main
```

If `main` already exists or any remote check is unexpected, stop and ask before pushing. Never push to the upstream MDS Harness repository.