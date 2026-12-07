# A blocked checkpoint waits for a person

## Context

The `reproduce`, `verify-fix` and `acceptance-criteria` checkpoints need an environment, for example a running bundle. When the environment cannot run the steps, the outcome is `blocked`.

## Decision

A `blocked` checkpoint makes the run wait for a person, also in a phase with `on_fail: fix`.

## Consequences

A fix of the code does not change the environment, so Spyhop does not spend a fix round on it.
