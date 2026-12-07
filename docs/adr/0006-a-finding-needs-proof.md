# A finding needs proof

## Context

A checkpoint is an agent, and an agent can report a problem that does not exist. A false finding starts a fix round that costs time and can change correct code.

## Decision

Each finding has a proof from 1 to 5: 1 the agent says so, 2 it gives the `file:line`, 3 it follows the failure step by step, 4 a command shows the failure, 5 the agent saw the failure in the running portal. A high finding needs proof 3, and a medium finding proof 2. Spyhop lowers the severity of a finding whose proof is too low. A finding with no proof field keeps its severity.

A `FAIL` becomes a `PASS` when all these conditions are true:

- it has no `outcome`;
- it has `commands`;
- after the lower severities, no high or medium finding that the branch introduces is left. A `pre_existing` finding does not count.

A `PASS` without commands, or with a high or medium finding that the branch introduces, is a `FAIL`.

## Consequences

- A finding with too little proof does not start a fix round.
- A checkpoint with an `outcome`, such as `not_fixed`, keeps its verdict: its outcome decides.
- The report shows the severity and the verdict that the agent gave.
