# Analysis Workflow (End-to-End)

This guide describes how we go from a new client request to an implementable, milestone-scoped plan with clear decisions, PRDs, and topic-structured artifacts.

## Roles (Personas)

- Analysis Coordinator: starts/closes analysis for a feature, maintains structure, synthesizes summary/milestones, updates PRD, promotes cross-cutting decisions to ADRs.
- Business Analyst: extracts goals, actors, constraints, acceptance criteria from sources.
- Architect: proposes design, interfaces, risks, and milestone plan.
- QA: proposes test strategy and acceptance tests; flags edge cases.
- Cloud/DevOps: proposes CI/CD, security, observability, and local dev setup.
- Agent: implements one milestone at a time (tests + docs included).

## Artifact Map

- Feature topic: docs/topics/`{feature}`/
  - source/: curated inputs
  - decisions/: feature-scoped decisions (ADR-lite)
  - memory/: per-persona rolling notes
  - topic.summary.md: consolidated snapshot & milestones
  - README.md: per-feature overview & quick links
- Cross-cutting decisions: docs/adr/
- Implementation plan: docs/topics/implementation-plan.md
- PRD: docs/prd/`{feature}`.prd.md

## Standard Flow

1. Intake (Issue)
   - Create an issue using “Requirements • Intake (Feature-Scoped)” with Feature slug and initial sources.
2. Start Analysis (Coordinator)
   - Ensure docs/topics/`{feature}`/ structure, seed README and topic.summary.md, add entry to implementation-plan.md, create PRD (docs/prd/`{feature}`.prd.md) from template.
3. Persona Passes
   - BA → Architect → QA → Cloud update their memory files and references; raise decision candidates.
4. Synthesis (Coordinator)
   - Update topic.summary.md (Snapshot, Milestones, Open Questions, Recent Decisions, Risks). Aggregate “Questions to Business” into PRD.
5. Decisions
   - Feature-scoped → docs/topics/`{feature}`/decisions/; Cross-cutting → ADR in docs/adr/ using template.
6. Close Analysis (Coordinator)
   - Update feature README (overview/links/current milestone), implementation-plan.md, PRD (finalized scope + answered vs outstanding questions with owners), and ensure topic.summary.md links ADRs.
7. Implementation
   - Open a milestone-sized PR (feature-scoped template). Agent implements. Repeat per milestone.

## Diagram

```mermaid
flowchart TD
  Intake["Issue: Intake (Feature)"] --> Start["Coordinator: Start Analysis"]
  Start --> Personas["BA → Architect → QA → Cloud"]
  Personas --> Synthesis["Coordinator: Synthesis"]
  Synthesis --> Decisions["Decisions: Feature → decisions/, Cross-cutting → ADR"]
  Decisions --> Close["Coordinator: Close Analysis"]
  Close --> Impl["Agent: Implement Milestone"]
  Impl -->|Next| Personas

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
  Decisions -. writes .-> ADR
  Close -. updates .-> PRD
  Close -. updates .-> Plan
```

## Notes

- Keep changes PR-sized (milestone per PR). All decisions are logged; nothing stays ephemeral.
- The Coordinator does not modify application code—only docs and decisions.

## Using Copilot prompts and instructions

- Workspace instructions live in `.github/copilot-instructions.md` and `.github/instructions/*.instructions.md`.
- Reusable prompts live in `.github/prompts/*.prompt.md`.
- In Copilot Chat, run: "Use prompt backend-dev" or open the prompt file and click Run. The assistant will automatically include instructions from `.github/`.
