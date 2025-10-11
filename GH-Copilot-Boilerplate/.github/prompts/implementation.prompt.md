---
mode: implementator
description: "Thin runner for Implementation Agent; defers standards to tech-stack and topic docs."
# tools are comming from mode definition, if defined here they will override those
# tools: []
---
Goal: Implement the current feature tasks for `{feature}` per the per-feature implementation plan (single-task WIP, user-selected).

Source of truth:
- Follow docs/tech-stack/* and project-wide `.github/copilot-instructions.md`.
- Use docs/topics/`{feature}`/topic.summary.md, decisions/, PRD, and docs/topics/implementation-plan.md for scope.

Run:
- Ask for the exact task id (or a queue of task ids). Work on one task at a time. Keep build/lint/tests green. Append concise notes under the task in the plan. Prepare a concise PR description when appropriate.

Output:
- Commit-ready changes plus a short summary of files changed and local verification.
