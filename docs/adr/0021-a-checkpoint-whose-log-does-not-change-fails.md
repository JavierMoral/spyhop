# A checkpoint whose log does not change fails

## Context

Spyhop examined the log of a turn for `agents.stall_minutes`, but not the log of a checkpoint. A checkpoint stopped only at `agents.checkpoint_timeout_minutes` (180). The agent of a `format` checkpoint waited in a shell loop whose condition was never true. Its log did not change for one hour, and Spyhop gave no alert.

## Decision

When the log of a checkpoint does not change for `agents.stall_minutes`, Spyhop stops its unit and records a `FAIL`, as for a checkpoint without a result in time. With `stall_minutes: 0`, only the timeout applies.

## Consequences

- A checkpoint that hangs ends after `stall_minutes` (60), not after `checkpoint_timeout_minutes`.
- A checkpoint with one command that writes nothing to the log for longer than `stall_minutes` also fails.
- Spyhop keeps the log sizes in memory. After a restart of the service, the count starts again.
- The `loop_calls` check is still only for turns.
