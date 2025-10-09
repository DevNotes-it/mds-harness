```prompt
---
mode: "business-analyst"
tools: ["codebase", "search"]
description: "Thin runner for Business Analyst; defers detailed rules to chatmode."
---
Goal: Elicit and structure requirements for `{feature}`.

Source of truth:
- Follow `.github/chatmodes/business-analyst.chatmode.md` (scope, memory/PRD updates).

Inputs:
- `{feature}` slug (ask if missing).

Run:
- Apply the chatmode workflow to extract goals, constraints, ACs, and update memory/PRD/summary.

Output:
- Minimal diffs; brief summary of changes and rationale.
```