```prompt
---
mode: "agent"
tools: ["codebase", "search"]
description: "Thin runner for Implementation Agent; defers standards to tech-stack and topic docs."
---
Goal: Implement the current milestone for `{feature}` per topic summary and plan.

Source of truth:
- Follow docs/tech-stack/* and project-wide `.github/copilot-instructions.md`.
- Use docs/topics/`{feature}`/topic.summary.md, decisions/, PRD, and docs/topics/implementation-plan.md for scope.

Run:
- Implement a single milestone-sized PR with code, docs, and tests. Keep secrets out of code. Update plan status if relevant. Prepare a concise PR description.

Output:
- Commit-ready changes plus a short summary of files changed and local verification.
```