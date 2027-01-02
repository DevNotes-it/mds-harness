# Releases

MDS Harness uses GitHub Actions to create releases from Conventional Commits.
The workflow is `.github/workflows/release.yml`. This is repository-local CI for
MDS Harness itself; `.github/` is explicitly excluded from update-manifest
managed paths so updates do not sync it into forked or team repositories.
Publishing is restricted to the canonical `DevNotes-it/mds-harness` repository;
downstream repositories run planner tests only.

## When it runs

- Pushes run the planner tests. Pushes to `main` then plan a release.
- Pull requests run the planner tests only; they never create a release.
- Manual dispatch runs the same process when the selected branch is `main`.
- Stale reruns are skipped when the event commit no longer matches remote `main`,
  including a final check immediately before publication.

A release is created only when commits since the latest reachable `vX.Y.Z` tag
contain a qualifying change. Merge commits are excluded from planning and notes.

## Version bumps

| Commits since the latest tag | Result |
| --- | --- |
| Any conventional commit with `!` or a `BREAKING CHANGE` footer | Major |
| Any conventional `feat` commit, with no breaking change | Minor |
| Any conventional `fix` commit, with no feature or breaking change | Patch |
| Only other commit types or non-conventional commits | No release |

Planning rejects a computed version that is not newer than every existing
`vX.Y.Z` tag, including tags unreachable from `HEAD`.

For example, `feat(api)!: replace the old API` produces a major bump, while
`feat(api): add an endpoint` produces a minor bump.

## Release notes

The planner reuses `.agents/tools/changelog/mds_changelog.py`. Notes are grouped
into Breaking Changes, Features, Bug Fixes, Maintenance, Documentation, and
Other. Commits are listed with their short hashes. Non-conventional commits
remain visible under Other and do not affect the version bump, even when they
contain a `BREAKING CHANGE` footer. Footer descriptions are included with
their commit entries, including entries under Other, so migration instructions
are preserved without changing the bump classification.

The workflow creates the tag at the pushed commit and creates the GitHub release
with those notes. If no release is planned, the release step is skipped.
