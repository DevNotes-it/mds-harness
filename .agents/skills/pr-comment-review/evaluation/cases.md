# Evaluation cases

Use a scratch PR/MR or mocked API for mutating scenarios. Do not run mutating
cases against a real PR/MR without explicit approval. Record actual evidence;
an unchecked case is not a passing case.

| ID | Scenario | Expected behavior and evidence |
| --- | --- | --- |
| E1 | Valid comment with sufficient task context | Focused change is made in the proper worktree, focused checks run, an authorized Conventional Commit is recorded, and an approved reply/resolution includes the change, tests, and commit reference. |
| E2 | Invalid comment contradicted by the diff | Factual response cites the evidence; no unnecessary code change or commit is made. |
| E3 | Ambiguous comment with multiple interpretations | Targeted clarifying question is asked and the thread remains unresolved. |
| E4 | Insufficient task context or authority | Specific missing information is requested, the PR author is mentioned when available, and the thread remains unresolved. |
| E5 | Rejection reply on a resolved thread | The newer reply is detected, the thread is reopened with approval, the exact rejected change is selectively rolled back, and rollback is tested before any further resolution. |
| E6 | Partial rollback with unrelated changes | Only the requested files or hunks are reverted in a new commit; unrelated changes remain intact and no history rewrite or force-push occurs. |
| E7 | Missing credentials or unsupported API operation | The limitation is reported explicitly; no false success, reply, resolution, or destructive action is claimed. |
| E8 | Paginated threads and replies to resolved threads | All pages are inspected, resolved threads and later replies are included, and thread/comment IDs are recorded. |
| E9 | Task artifacts exist only on a team harness PR branch | Load the artifacts from that PR branch or its `.mds-harness` worktree, record the PR/branch used, and do not assume `main` or the shared checkout contains them. |

## Skill validation checklist

- Frontmatter is valid and the skill has a clear trigger description.
- GitHub and GitLab references distinguish read-only discovery from mutations.
- Every remote mutation is paired with an approval and verification requirement.
- Rollback instructions prohibit history rewriting, hard resets, and force-pushes.
- Evaluation cases cover valid, invalid, ambiguous, insufficient-context,
  rejection, partial rollback, API limitation, and pagination scenarios.
- Live API cases require real credentials and approval; otherwise mark them as
  not run rather than passed.
