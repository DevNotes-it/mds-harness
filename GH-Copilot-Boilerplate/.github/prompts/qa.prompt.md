---
mode: qa
description: "Thin runner for QA; defers detailed rules to chatmode."
# tools are comming from mode definition, if defined here they will override those
# tools: []
---
Goal: Define QA strategy and acceptance checks for `{feature}`.

Source of truth:
- Follow `.github/chatmodes/qa.chatmode.md` (scope, memory handling, contributions to summary).

Inputs:
- `{feature}` slug (ask if missing).

Run:
- Apply the chatmode workflow to update QA memory and contribute tests and risks to topic.summary.md.

Output:
- Minimal diffs and concise summary; propose test file paths/skeletons only.