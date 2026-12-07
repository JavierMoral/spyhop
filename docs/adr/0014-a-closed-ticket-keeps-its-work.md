# A closed ticket keeps its work

## Context

When a ticket closes, Spyhop removes its worktree. The worktree can hold work that is not anywhere else.

## Decision

- A merged branch is deleted with the worktree. An unmerged branch is kept, and a reopened ticket continues from it.
- When Orca refuses to remove a worktree, for example because it has uncommitted changes, its status is `CLEANUP_BLOCKED`, and Spyhop tries again in the next cycles.
- Before the removal, Spyhop copies the `CLAUDE-*.md` files, which are not in Git, to the archive. When the copy fails, Spyhop keeps the worktree and tries again in the next cycle.

## Consequences

A closed ticket never loses committed work, uncommitted work or the files of its agents.
