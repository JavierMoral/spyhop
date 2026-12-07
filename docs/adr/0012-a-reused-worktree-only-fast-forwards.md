# A reused worktree only fast-forwards

## Context

A run can use a worktree again: the worktree of an earlier run, a worktree that Orca links to the ticket, or a kept branch of a reopened ticket. Someone can push to the branch while the ticket waits. The local branch then stays behind, and the run works on old code. A worktree can also hold unpushed commits or uncommitted changes, which a reset would destroy.

## Decision

When a run starts on a worktree that it uses again, Spyhop fetches the branch from `origin` and runs `git merge --ff-only`, only when HEAD is on the branch, the worktree has no changes, and the branch is only behind `origin`. Otherwise the worktree stays as it is. The log tells what happened, or why nothing happened. A new worktree is not refreshed.

- The fetch has a limit of 60 seconds, because the launch of the runs waits for it.
- The fast-forward has a limit of 600 seconds, because a stop in the middle of a checkout leaves the worktree half updated.
- A failure of the refresh does not stop the run.

## Considered alternatives

- Set `GIT_SSH_COMMAND` with `BatchMode=yes`: rejected, because it replaces the `core.sshCommand` of the person, and the daemon has no terminal for a prompt.
- Catch every exception in the refresh: rejected, because it hides real errors. The refresh reads the output of Git defensively and gives a reason instead.

## Consequences

The remote is always `origin`. A branch that the person pushes to another remote is not found, and the log says so.
