---
mode: coordinator
description: "Thin runner for Coordinator; defers detailed rules to chatmode."
# tools are comming from mode definition, if defined here they will override those
# tools: []
---
Goal: Coordinate the feature lifecycle for `{feature}` (bootstrap → iterative analysis → close analysis → handoff to implementator → close implementation).

Source of truth:
- Follow `.github/chatmodes/coordinator.chatmode.md` exactly (guardrails, steps, and close policy).

Inputs:
- `{feature}` slug (ask if missing).

Run:
- Apply the chatmode workflow (bootstrap → synthesis → decisions → close analysis → handoff to implementator → close implementation). Defer tech-stack edits until the relevant close phase as defined in the chatmode.

Output:
- Minimal diffs to docs with a brief summary of files changed and rationale.
