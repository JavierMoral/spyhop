# A change of the inputs respects the rounds

## Context

A failed round started again by itself when the inputs of a failed checkpoint changed, also after the last round of the phase. In the run of LPD-120262, the `ticket` input of `mutation` changed during round 3 of a phase with `rounds: 3`. Round 4 started without a fix and without a request of a person, and ran all nine checkpoints for 36 minutes.

## Decision

In a phase with `on_fail: fix`, a change of the inputs starts a new round only while the phase has rounds left: the number of the round is less than `rounds`. After the last round, only a request of a person starts a new round (`spyhop checkpoints rerun`).

## Consequences

- After the last round, the run waits with `checkpoints_failed`, also when the inputs change.
- A change of the ticket during the last round does not start another round.
- In a phase with `on_fail: human`, a change of the inputs starts a new round after each failed round, as before. `rounds` counts only the rounds of a phase with `fix`.
