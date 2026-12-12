# Unrun tests get a tests turn

## Context

Spyhop compares the test commands of a done turn with the Bash calls of the turn. In the run of LPD-120262, the context of an `answer` turn was compacted after 45 minutes. The agent gave its test commands "reconstructed from notes", with placeholders such as `<the three changed specs>`. The turn was `unfinished`: it used the only restart of the run, and the `continue` turn ran all the tests again for 14 minutes.

## Decision

A done turn whose result gives a test command that the turn did not run has the outcome `unrun_tests`. A `tests` turn resumes the same session with the commands that Spyhop did not find and the path of the stream of the turn. The agent copies the exact Bash calls from the stream, or runs a test that is not there. The run does not count a restart. Spyhop compares the commands of the `tests` turn with the Bash calls of the `tests` turn and of the turn that it corrects. When the `tests` turn also gives such a command, it is `unfinished`, and the usual restart applies.

## Consequences

- A `tests` turn does not need to write CLAUDE-RESULT.md again. When the turn that it corrects made commits, its result must give test commands, or it is `unfinished`.
- The plan agent runs no tests: Spyhop does not compare the test commands of a plan turn.
- A turn with an uncommitted change or without CLAUDE-RESULT.md is `unfinished`, as before: the `tests` turn is only for the test commands.

## Rejected alternatives

- Only a change of the prompt, which tells the agent to copy the commands from the stream before the result.
