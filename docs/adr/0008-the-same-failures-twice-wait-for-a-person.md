# The same failures twice wait for a person

## Context

A checks phase with `on_fail: fix` gives the implementation agent `rounds` rounds. When a fix does not change the failures, more rounds cost tokens and do not help.

## Decision

When a round after a fix fails with the same failures as the round before it, the run waits for a person and does not use its other rounds. The same failures are the same checkpoints that fail, with high or medium findings in the same files.

## Consequences

The person decides: fix the cause and run `spyhop checkpoints rerun`, or accept with `spyhop checkpoints accept`.
