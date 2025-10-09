# Topics Workflow Guide

Use this structure to capture and implement requirements on a per-feature basis.

## Topic structure per feature

```text
docs/topics/{feature}/
  source/       # curated inputs (briefs, research, user needs)
  decisions/    # ADR-lite, atomic and timestamped
  memory/       # persona rolling notes (BA/Architect/QA/Cloud/Agent)
  topic.summary.md  # consolidated snapshot after each milestone
  README.md     # REQUIRED: feature overview & quick links
```

If the topic folder does not exist, create it before working.

## Per-feature README (required)

Every feature topic MUST include a `README.md` at `docs/topics/{feature}/README.md` with:

- Overview: short description and business value
- Scope & boundaries: what’s in/out, key constraints
- Links: to `source/`, `decisions/`, `memory/`, and `topic.summary.md`
- Current milestone: what’s being implemented now (link to PR/issue)
- Getting started (optional): local dev notes if unique to this feature

You can use the template at `docs/topics/_templates/FEATURE_README.template.md` when creating a new topic.

## Persona flow (feature-scoped)

- Business Analyst: summarize goals, actors, constraints, ACs from docs/topics/{feature}/source/
- Architect: design, risks, and milestone plan; move ratified decisions to decisions/
- QA: test strategy and acceptance tests; do not change prod code
- Cloud/DevOps: CI/CD, security, observability notes, local development environment setup (Docker preferably)
- Agent: implement one milestone at a time; small PRs with tests

Recommended orchestration:

- Analysis Coordinator: start/close analysis for {feature}, ensure topic structure exists, synthesize summary/milestones, promote cross-cutting decisions to ADRs, and update the implementation plan.

Each persona updates only their memory file under docs/topics/{feature}/memory/ and references source/ and decisions/.

## Creating a new feature topic

When decisions lead to a new feature:

1. Create folders:

- docs/topics/{feature}/source/
- docs/topics/{feature}/decisions/
- docs/topics/{feature}/memory/

1. Add docs/topics/{feature}/topic.summary.md (minimal snapshot).

1. Add docs/topics/{feature}/README.md (use the template), summarizing the feature and linking to the above.

1. Start with a Requirements • Intake issue and link the new folder.

## Implementation planning

Track cross-feature plan and ordering in docs/topics/implementation-plan.md.

Keep PRs milestone-sized, reference the feature slug, and update summary/decisions accordingly.
