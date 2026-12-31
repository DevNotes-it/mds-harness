# SDLC flows

How work moves from idea to merge. This folder is the source of truth for the
flows; the `sdlc-flows` skill routes to these files.

## Pick a flow by size

The Coordinator infers the flow from the request. The developer can name one
instead, or skip steps — a skip is recorded in the task definition as the
developer's decision.

| Flow | Use it for | File |
| --- | --- | --- |
| Fast track | A small change or fix | [fast-track.md](fast-track.md) |
| Task | A standard unit of work | [task.md](task.md) |
| Epic | Large work | [epic.md](epic.md) |
| Spike / research | A time-boxed question | [spike-research.md](spike-research.md) |
| Hotfix | A production emergency | [hotfix.md](hotfix.md) |

## Task types (metadata, not flows)

The Coordinator tags the type; the flow is chosen by size.

`quick-fix` · `bug` · `feature` · `chore` · `refactor` · `docs` · `devops`

- `bug` adds: reproduce → isolate root cause → regression test — wherever it lands.
- `spike` and `hotfix` override by nature: they set the flow directly.

## Gates (when each document is required)

| Document | Required when |
| --- | --- |
| Task definition | Every task and epic task — before code. |
| Implementation plan | Every epic and spike — the map tasks execute against. |
| PRD | A feature or epic with product scope — before building. |
| ADR | A cross-cutting architecture / stack / policy decision. |
| PDR | A product / scope / roadmap decision with impact. |
| Meeting notes | A meeting produced decisions worth keeping. |
| User stories | Feature work needs acceptance criteria. |

A gate is a reminder, not a wall: the developer can skip a document, but the
skip is recorded in the task definition as their decision.

When a gate requires a document, the Coordinator resolves **where it lives**
from the target repo's `docs` config (`config.yaml`). There is no global
assumption — an unset location is discovered on first use: scan the repo,
suggest, confirm with the developer, record the answer. See
[configuration.md](../configuration.md) for the schema.

## Where artifacts live

Each new task has its own team harness worktree under the task root. Planning
artifacts live there, under `sdlc/`:

```text
.worktrees/<project>/<ticket>-<slug>/.mds-harness/
  sdlc/<project-id>/
    epics/<ticket>-<slug>/
      README.md               # overview + links
      implementation-plan.md  # the map: tasks, status, dependencies
      summary.md              # snapshot, milestones, open questions, decisions, risks
      memory/                 # per-role analysis: ba, architect, qa, devops, security, research
      decisions/              # ADR-lite decision candidates
    tasks/<ticket>-<slug>/
      task-definition.md      # id / title / status / owner / branch / links
      implementation-plan.md
      handover.md             # the single resume point
      memory/<agent>/<session>.md   # per-session working memory
    spikes/<ticket>-<slug>/
      findings.md             # result + follow-up task definitions
```

The shared `.mds-harness/sdlc/` tree remains supported as a fallback for
existing tasks. Every change under `sdlc/` reaches `main` through a branch →
PR/MR → merge. Code never goes there; the task definition's repository index
links to the code worktrees.

How agents store memory, who owns each file, and the scoped-read / compact-handoff
rules: [memory.md](memory.md).