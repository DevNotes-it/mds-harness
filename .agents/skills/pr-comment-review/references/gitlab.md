# GitLab reference

Use an authenticated GitLab API client such as `glab api`, or another available
API tool. Replace `:id` with the numeric project ID or URL-encoded project
path and `:iid` with the merge request IID. The main skill requires explicit
approval for every remote mutation.

## Inspect discussions and comments

List merge request discussions, including diff notes and replies:

```text
GET /projects/:id/merge_requests/:iid/discussions
```

List general merge request notes when separate general-comment coverage is
needed:

```text
GET /projects/:id/merge_requests/:iid/notes
```

Paginate both endpoints. Record discussion IDs, note IDs, note types, bodies,
authors, timestamps, `resolved`, and `resolvable`. Do not assume that the Notes
API and Discussions API return the same items; use both when the workflow
requires general comments and thread replies.

A typical CLI inspection command is:

```shell
glab api "projects/:id/merge_requests/:iid/discussions"
```

## Reply, resolve, and reopen

These are remote mutations and require explicit approval:

- Reply to a discussion:
  `POST /projects/:id/merge_requests/:iid/discussions/:discussion_id/notes`
  with `body`.
- Resolve or reopen a discussion:
  `PUT /projects/:id/merge_requests/:iid/discussions/:discussion_id`
  with `resolved=true` or `resolved=false`.
- Add a general MR note when needed:
  `POST /projects/:id/merge_requests/:iid/notes` with `body`.

Every `body` the agent posts must start with the `[BOT]` / `----` marker block
(see the main skill's Bot marker section).

Inspect the response and verify the discussion or note afterward. Permissions,
GitLab versions, and resolution capabilities vary; if the API cannot perform or
verify the operation, leave the thread unresolved and report the limitation.

Reference: <https://docs.gitlab.com/api/discussions/>
