# A wait for a person holds no agent slot

## Context

`application.max_concurrent_agents` limits the runs that work at the same time, and its default is 1. A run that waited for a person kept its slot, so that its agent resumed as soon as the person answered. With one slot, a plan that waited for its review stopped all the other tickets, also when the person snoozed the wait for days.

## Decision

A run that works holds a slot. A run that waits for a person holds a slot only while a process of the run still runs. Such a process is the turn of an agent in `agent_stalled`, or a turn or a checkpoint without a result in time. Any other wait holds no slot.

While all the slots are busy, the supervisor does not move a run that waits without a slot. Each next step of such a run can start a process. These steps are an approval, changes to the plan, a message, and an acceptance of the failed checkpoints. A new round of checkpoints and a round that starts again after a change of its inputs are also such steps. One check before all these steps covers them, so a new path cannot forget it. A request of the person stays pending, and the run continues when a slot is free. The supervisor runs before the launcher in each cycle, so a run that continues gets a free slot before a new run.

The commands of a request (`spyhop approve`, `replan`, `tell`, `checkpoints accept` and `checkpoints rerun`) tell the person when the request waits for a free slot.

## Consequences

- While a plan waits for its review, the next ticket starts.
- An answer of a person can wait for a slot. The command that gives the answer says so, but the supervisor session gets no notice.
- While all the slots are busy, a run that waits without a slot does not see a change of its inputs, and its supervisor session gets no notice of it. A wait that did not reach the session still goes again. The janitor, not the supervisor, removes the worktree of a closed ticket, so that removal does not wait.
- More worktrees can have work in progress at the same time than `max_concurrent_agents`.
