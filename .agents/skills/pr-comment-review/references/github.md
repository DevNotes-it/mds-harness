# GitHub reference

Use the GitHub CLI or GraphQL API with the authenticated account. Read-only
inspection is separate from the remote mutations below; the main skill requires
explicit approval for every mutation.

## Inspect the PR and comments

- PR metadata and general conversation:
  `gh pr view <number> --repo <owner/repo> --json number,title,author,headRefName,baseRefName,url,comments`
- Review comments through REST:
  `gh api repos/<owner>/<repo>/pulls/<number>/comments --paginate`
- General issue/PR comments through REST:
  `gh api repos/<owner>/<repo>/issues/<number>/comments --paginate`

The REST review-comment endpoint does not provide thread resolution state, and
the issue-comment endpoint does not contain review-thread replies. Use
GraphQL `reviewThreads` to inventory threads, including resolved threads and
their replies. Paginate both threads and comments; do not mistake a first page
for the complete inventory.

Example GraphQL query shape:

```graphql
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      reviewThreads(first: 100) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          isResolved
          isOutdated
          path
          comments(first: 100) {
            pageInfo { hasNextPage endCursor }
            nodes {
              id
              databaseId
              body
              createdAt
              author { login }
            }
          }
        }
      }
    }
  }
}
```

## Reply, resolve, and reopen

These are remote mutations and require explicit approval:

- Reply: `addPullRequestReviewThreadReply`, with
  `pullRequestReviewThreadId` and `body` in its input.
- Resolve: `resolveReviewThread`, with `threadId` in its input.
- Reopen: `unresolveReviewThread`, with `threadId` in its input.

Every `body` the agent posts must start with the `[BOT]` / `----` marker block
(see the main skill's Bot marker section).

Use the GraphQL API through the available authenticated client. Inspect the
response for errors and verify the new comment and `isResolved` state with a
follow-up read. Do not assume that a mutation request succeeded. Permissions
and API availability can differ; if they are insufficient, leave the thread
unresolved and report the limitation.

Reference: <https://docs.github.com/en/graphql/reference/pulls>
