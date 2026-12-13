---
name: sdlc-flows
description: "Route to the MDS SDLC flow definitions. The flows live in docs/flows/; this skill points to them. Used by the Coordinator and /mds-start-work."
---

# SDLC flows router

The flow definitions live in `docs/flows/` (the source of truth). Route to them;
do not restate them here.

- Pick a flow by size and read the cross-flow rules (task types, gates, where
  `sdlc/` artifacts live): `.mds-harness/docs/flows/README.md`.
- Read the matching flow file for the steps:
  - `.mds-harness/docs/flows/fast-track.md`
  - `.mds-harness/docs/flows/task.md`
  - `.mds-harness/docs/flows/epic.md`
  - `.mds-harness/docs/flows/spike-research.md`
  - `.mds-harness/docs/flows/hotfix.md`