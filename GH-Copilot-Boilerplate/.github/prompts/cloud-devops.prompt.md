---
mode: cloud-devops
description: "Thin runner for Cloud/DevOps; defers detailed rules to chatmode."
# tools are comming from mode definition, if defined here they will override those
# tools: []
---
Goal: Propose infra/CI/CD/security/observability for `{feature}`.

Source of truth:
- Follow `.github/chatmodes/cloud-devops.chatmode.md` (scope, memory, ordering impacts).

Inputs:
- `{feature}` slug (ask if missing).

Run:
- Apply the chatmode workflow to update Cloud memory, suggest infra/CI/CD tasks, and contribute to topic.summary.md and implementation-plan.md.

Output:
- Minimal diffs; concise summary with rationale.
