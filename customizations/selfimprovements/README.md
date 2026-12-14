# Self-improvement staging

Staging area for agent-proposed improvements to installed skills. This
directory is team data: committed to your team harness repo and never touched by
`/mds-update` (an excluded path in `update-manifest.yaml`).

The flow — copy a skill here, improve the copy, then promote / contribute
upstream / discard — lives in the `self-improvement` skill
(`.agents/skills/self-improvement/SKILL.md`). Harness files are never edited in
place; improvements live in this layer so `/mds-update` stays clean.
