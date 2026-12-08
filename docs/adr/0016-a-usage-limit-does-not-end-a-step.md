# A usage limit does not end a step

## Context

When the account reaches a usage limit, `claude -p` ends at once with `is_error` and a text such as "You've hit your 5-hour limit · resets 1pm". Spyhop took this as the result of the step. Checkpoints got a `FAIL`, which started fix turns. Turns got `lost`, which used the restarts of the run. A turn with no work got `resume_failed`, which started a new session and lost the context of the agent.

## Decision

When the result of a step is an error whose text names a usage limit, the result does not count. Spyhop deletes it, keeps the time and the text in a file next to it, and starts the same step again after 15 minutes, in the same unit name and the same session. It does this again while the limit lasts. The step stays `RUNNING`, and the run does not count a restart.

## Consequences

- During a limit, Spyhop tries each step again every 15 minutes. Each try ends at once.
- Spyhop does not read the reset time from the text, because its form can change.
- Other errors of `claude -p` are results, as before.
- A limit can stop an exclusive checkpoint before it restores the worktree. Then the checkpoint does not start again on the changed worktree: it gets a `FAIL` that lists the changes, as after a restart of the machine.
