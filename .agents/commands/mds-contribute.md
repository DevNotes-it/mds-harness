---
name: mds-contribute
description: "Contribute an improvement to the MDS Harness upstream: a fork-based PR/MR to harness.source_repository using your own gh / glab login. Serves the self-improvement 'contribute upstream' path."
---

Contribute an improvement to the MDS Harness upstream
(`harness.source_repository`) through a fork + PR/MR, using the developer's own
`gh` / `glab` login. You keep the judgment: what to contribute, the fork /
branch state, and the PR/MR content.

**Argument:** optional. With no argument, contribute a staged self-improvement
from `customizations/selfimprovements/`. With a path or a description, contribute
that change.

## Rules

- Never push to the team harness repo or the upstream directly. Everything goes
  through a fork + PR/MR.
- Never modify the installed `.mds-harness/` in place. Work in a fresh scratch
  clone of the fork, outside the project root.
- Read the staged item, but never change `customizations/selfimprovements/`;
  after contributing, the developer decides to promote or discard it.
- Confirm the platform (github / gitlab) from the `source_repository` URL host;
  never guess it silently.

## Steps

1. Confirm `.mds-harness` exists and `.mds-harness/config.yaml` is readable. If
   either is missing, tell the developer to install first (attach `install.md`
   and prompt "install mds harness"), then stop.
2. **What to contribute.** No argument: list
   `customizations/selfimprovements/`; if an item is staged, confirm it is the
   one to contribute. With an argument: use the given path or description.
3. **Target + platform.** Read `harness.source_repository` from the config.
   Infer the platform from the URL host (`github.com` → github; otherwise
   confirm). Confirm with the developer before forking.
4. **Credentials.** `gh auth status` (github) or `glab auth status` (gitlab). If
   not logged in, tell the developer to log in and their account to fork to, then
   stop.
5. **Fork + clone in a scratch dir.** Create a fresh temporary directory outside
   the project root and work only there:
   - github: `gh repo fork <source_repository> --clone` — the fork becomes
     `origin`, the source `upstream`.
   - gitlab: `glab repo fork <source_repository> --clone`.
6. **Apply + commit.** In the scratch clone, create a branch
   (`contribute/<short-name>`), apply the improvement (copy the staged file to
   its target path), and commit with Conventional Commits
   (`fix(<scope>): …` or `feat(<scope>): …`).
7. **Push + PR/MR.** Push the branch to your fork and open a PR/MR against
   `source_repository`, using the contribution template
   (`.mds-harness/templates/contribution.md`) for the description. The body
   starts with the `[BOT]` / `----` marker block (the template carries it) so
   reviewers can see the PR is agent-authored:
   - github: `gh pr create --repo <owner>/<repo> --head <you>:<branch> --title …
     --body …`
   - gitlab: `glab mr create --source-branch <branch> --target-branch <default>
     --title … --description …`
8. **Report.** The PR/MR URL, what was contributed, and a reminder that the
   staged self-improvement can now be promoted or discarded. Clean up the
   scratch dir.
