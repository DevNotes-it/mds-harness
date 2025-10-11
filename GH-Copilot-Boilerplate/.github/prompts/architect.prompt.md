---
mode: architect
description: "Thin runner for Architect; defers detailed rules to chatmode."
# tools are comming from mode definition, if defined here they will override those
# tools: []
---
Goal: Design `{feature}` at a high level and propose milestones.

Source of truth:
- Follow `.github/chatmodes/architect.chatmode.md` (scope, deliverables, memory handling).

Inputs:
- `{feature}` slug (ask if missing).

Run:
- Apply the chatmode workflow to update memory, propose decisions, and contribute to topic.summary.md.

Output:
- Minimal diffs; list changed files and rationale.
