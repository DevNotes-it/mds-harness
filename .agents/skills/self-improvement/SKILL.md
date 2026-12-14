---
name: self-improvement
description: "Improve an installed skill when a gap is noticed. Stage the improvement in customizations/selfimprovements/, never edit the harness file in place, then promote, contribute upstream, or discard."
---

# Self-improvement

Use this when a session reveals a gap in an installed skill — a missing step,
something wrong, or a way it could work better. Harness files are never edited
in place; the improvement lives in the customization layer, so `/mds-update`
stays clean.

## Stage

1. Copy the skill into `customizations/selfimprovements/<skill>/` (the staging
   area). Never edit the harness file under `.agents/skills/` in place.
2. Improve the copy in the staging area.

## Ask

Show the developer the improvement and ask. Offer the three outcomes:

- **Promote** — move the improved skill into `customizations/<skill>/`. It
  overrides the harness default at runtime (precedence: repo > project >
  harness) and is committed to the team harness repo, shared with the team.
- **Contribute upstream** — run `/mds-contribute` to open a fork-based PR/MR to
  `harness.source_repository` with the improved general skill, using the
  developer's existing `gh` / `glab` login.
- **Discard** — delete the staged copy.

## After a skill was promoted

When a new upstream release ships its own version of a skill the team improved,
the update report flags the overlap: keep, retire, or rework. If the team's
upstream contribution was merged, the customization is redundant — retiring it
is suggested.
