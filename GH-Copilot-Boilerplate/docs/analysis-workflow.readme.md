# Analysis Workflow (End-to-End)

This guide describes how we go from a new client request to an implementable, milestone-scoped plan with clear decisions, PRDs, and topic-structured artifacts.

## Roles (Personas)

- Coordinator: orchestrates the full lifecycle for a feature (bootstrap → iterative analysis → close analysis → close implementation). Maintains topic structure, synthesizes summary/milestones, keeps PRD current, promotes cross-cutting decisions to ADRs, and updates the tech-stack docs at closure.
- Business Analyst: extracts goals, actors, constraints, acceptance criteria from sources.
- Architect: proposes design, interfaces, risks, and milestone plan.
- QA: proposes test strategy and acceptance tests; flags edge cases (including security and performance risks).
- Cloud/DevOps: proposes CI/CD, security, observability, and local dev setup.
- Implementator: implements tasks from the per-feature implementation plan (single-task WIP, tests + docs included).

## Artifact Map

- Feature topic: docs/topics/{feature}/
  - source/: curated inputs
  - decisions/: feature-scoped decisions (ADR-lite)
  - memory/: per-persona rolling notes
  - topic.summary.md: consolidated snapshot & milestones
  - README.md: per-feature overview & quick links
- Cross-cutting decisions: docs/adr/
- Implementation plan: docs/topics/implementation-plan.md
- PRD: docs/prd/{feature}.prd.md

## Standard Flow

1. Intake (Issue)
   - Create an issue using “Requirements • Intake (Feature-Scoped)” with Feature slug and initial sources.
2. Start Analysis (Coordinator)
   - Ensure docs/topics/{feature}/ structure, seed README and topic.summary.md, add entry to implementation-plan.md, create PRD (docs/prd/{feature}.prd.md) from template.
3. Persona Passes (Iterative)
   - BA → Architect → QA → Cloud update their memory files and references; raise decision candidates.
   - Loop back as needed if Coordinator finds gaps; the loop can target all or only specific personas
   - BA may update PRD sections (Summary, Goals, Stakeholders/Personas, Questions to Business) and should bump the PRD "Last updated" date.
4. Synthesis (Coordinator)
   - Update topic.summary.md (Snapshot, Milestones, Open Questions, Recent Decisions, Risks). Aggregate “Questions to Business” into PRD.
5. Decisions
   - Feature-scoped → docs/topics/{feature}/decisions/; Cross-cutting → ADR in docs/adr/ using template.
6. Close Analysis (Coordinator)
   - Run Close Verification: confirm all questions are answered or intentionally deferred with owner/target date
   - Update feature README (overview/links/current milestone), implementation-plan.md, PRD (finalized scope + answered vs outstanding questions with owners), and ensure topic.summary.md links ADRs.
7. Implementation (Implementator)
   - Coordinator hands off an execution-ready per-feature plan
   - Implementator executes tasks one at a time (user-selected), keeps build/lint/tests green, and appends concise notes under each task
8. Close Implementation (Coordinator)
   - Consolidate implementator notes into topic.summary.md, update PRD, formalize ADRs, update tech-stack docs if impacted, and mark feature Done in the main plan

## Diagram

```mermaid
flowchart TD
   Intake["Issue: Intake (Feature)"] --> Start["Coordinator: Start Analysis"]
   Start --> Personas["BA → Architect → QA → Cloud"]
   Personas --> Synthesis["Coordinator: Synthesis"]
   Synthesis --> Decisions["Decisions: Feature → decisions/, Cross-cutting → ADR (pending)"]
   Decisions --> CloseA["Coordinator: Close Analysis (Verification)"]
   CloseA --> Impl["Implementator: Execute per-feature plan (one task at a time)"]
   Impl --> CloseI["Coordinator: Close Implementation"]
   CloseI --> Done["Feature Done"]
   Impl -->|Gaps| Personas

   subgraph Artifacts
      Topic["docs/topics/{feature}/"]
      PRD["docs/prd/{feature}.prd.md"]
      ADR["docs/adr/"]
      Plan["docs/topics/implementation-plan.md"]
   end

   Start -. creates/links .-> Topic
   Start -. creates .-> PRD
   Synthesis -. updates .-> Topic
   Synthesis -. aggregates Qs .-> PRD
   Decisions -. notes .-> ADR
   CloseA -. updates .-> PRD
   CloseA -. updates .-> Plan
   CloseI -. formalizes .-> ADR
   CloseI -. updates .-> PRD
   CloseI -. marks Done .-> Plan
```

## Notes

- Keep changes PR-sized (milestone per PR). All decisions are logged; nothing stays ephemeral.
- The Coordinator does not modify application code—only docs and decisions.
- Implementator modifies code/tests per the plan and notes changes under each task; Coordinator later consolidates outcomes.

## Using Copilot prompts and instructions

- Workspace instructions live in `.github/copilot-instructions.md` and `.github/instructions/*.instructions.md`.
- Reusable prompts live in `.github/prompts/*.prompt.md`.
- In Copilot Chat, run: "Use prompt backend-dev" or open the prompt file and click Run. The assistant will automatically include instructions from `.github/`.
