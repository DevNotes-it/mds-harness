---
mode: agent
description: 'Generator: role-specific Copilot instructions'
# tools are comming from mode definition, if defined here they will override those
# tools: []
---
Goal: Generate or update role-specific instruction files that guide Copilot.

Reference docs:
- Custom Instructions: https://code.visualstudio.com/docs/copilot/customization/custom-instructions
- Prompt Files: https://code.visualstudio.com/docs/copilot/customization/prompt-files

Inputs to ask for:
- Role (backend-dev, frontend-dev, qa-frontend, qa-backend, devops)
- Scope (files/folders globs)
- Key responsibilities and acceptance criteria

Produce:
- A new `.instructions.md` under `.github/instructions/ROLE.instructions.md` with front matter `applyTo` and concise guidance.
- Update this prompt’s output with a summary of changes and where it was written.
