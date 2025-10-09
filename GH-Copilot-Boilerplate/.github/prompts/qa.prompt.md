```prompt
---
mode: "qa"
tools: ["codebase", "search"]
description: "Thin runner for QA; defers detailed rules to chatmode."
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
```