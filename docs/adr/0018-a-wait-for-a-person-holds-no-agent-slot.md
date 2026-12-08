# A wait for a person holds no agent slot

## Context

`application.max_concurrent_agents` limits the runs that work at the same time, and its default is 1. A run that waited for a person kept its slot, so that its agent resumed as soon as the person answered. With one slot, a plan that waited for its review stopped all the other tickets, also when the person snoozed the wait for days.

## Decision

Only a run that works, or a run that waits with `agent_stalled`, holds a slot. In `agent_stalled` the turn of the agent still runs. Any other wait holds no slot, because no process of the run works.

When a person gives a waiting run a request that starts a process (an approval, changes to the plan, a message, an acceptance of the failed checkpoints, or a new round of checkpoints) and all the slots are busy, the supervisor does not act on it. The request stays pending, and the run resumes when a slot is free. The supervisor runs before the launcher in each cycle, so a run that resumes gets a free slot before a new run.

## Consequences

- While a plan waits for its review, the next ticket starts.
- An answer of a person can wait for a slot. The log of the daemon says so, but the supervisor session gets no notice.
- More worktrees can have work in progress at the same time than `max_concurrent_agents`.
