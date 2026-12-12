# A person can skip a checkpoint for the run

## Context

In the run of LPD-120262, `variants` failed in each of the four rounds with findings that the person had left out of the ticket. Each round ran it again, and the run waited for `spyhop checkpoints accept` at the end. `accept` applies only to the current round.

## Decision

`spyhop checkpoints skip KEY NAME` skips a checkpoint for the rest of the run. Spyhop stores the skip as a `skip` request of the run that is never consumed. In the next rounds, the checkpoint does not start. Its `FAIL` does not count, does not go to the fix turn, and does not start a round when its inputs change. A run that waits with `checkpoints_failed` only for a skipped checkpoint goes on to the next phase. The command accepts only a checkpoint of the current checks phase or of a later one.

## Consequences

- A skipped checkpoint that runs when the person skips it finishes, but its verdict does not count.
- The last report of a skipped checkpoint stays in the worktree.
- A skip cannot be undone. A new run (`spyhop retry`) has no skips.

## Rejected alternatives

- Skip in `spyhop checkpoints accept`, for the failed checkpoints of the round.
- Skip in the answer to a question of the agent.
