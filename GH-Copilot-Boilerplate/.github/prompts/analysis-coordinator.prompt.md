```prompt
---
mode: "analysis-coordinator"
tools: ["codebase", "search"]
description: "Thin runner for Analysis Coordinator; defers detailed rules to chatmode."
---
Goal: Coordinate analysis for `{feature}`.

Source of truth:
- Follow `.github/chatmodes/analysis-coordinator.chatmode.md` exactly (guardrails, steps, and close policy).

Inputs:
- `{feature}` slug (ask if missing).

Run:
- Apply the chatmode workflow (bootstrap → synthesis → decisions). Defer any tech-stack edits until the user says "close analysis".

Output:
- Minimal diffs to docs with a brief summary of files changed and rationale.
```