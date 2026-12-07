# Each turn writes its result

## Context

Spyhop decides whether a turn of the implementation agent finished from the worktree, not from the words of the agent. A `CLAUDE-RESULT.md` from an earlier turn can describe old work: for example, it says that no test ran, and a later turn ran the tests.

## Decision

A turn of the implementation agent is `done` only when:

- the worktree has no uncommitted changes;
- the turn wrote `CLAUDE-RESULT.md` (its modification time is after the prompt of the turn);
- a turn that made commits gives the test commands that it ran, and the turn really ran them.

Otherwise the turn is `unfinished`, and the agent gets a `continue` turn with the reason.

The plan agent has the same rule for `CLAUDE-PLAN.md`, except in a `message` or `answer` turn, which can be a question about the plan and change nothing. The common part of the prompt of each turn asks the agent to write `CLAUDE-RESULT.md` again in the turn, with the final state.

## Consequences

- A `continue`, `answer` or `message` turn that only finishes earlier work also writes `CLAUDE-RESULT.md`.
- The verify world found the case where the prompt did not ask for it: the run waited with `unknown_state` although the work was correct.
