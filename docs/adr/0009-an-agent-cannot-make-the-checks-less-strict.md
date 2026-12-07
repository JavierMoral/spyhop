# An agent cannot make the checks less strict

## Context

An agent that must make the checks pass can also change the checks.

## Decision

- The `spyhop guard` hook refuses each change, through the file tools, of a file that configures the checks: `checkstyle*.xml`, `source-formatter*`, the ESLint and Prettier configurations, and `.claude/settings*.json`.
- The guard does not see a shell command, for example `sed -i`. So after a fix, Spyhop also compares HEAD with the first round of the phase. When the fix changes one of these files, removes assertions from a test, or disables a test, the run waits for a person, also when each checkpoint passed.

## Consequences

When a ticket needs such a change, the person makes it, or reads the change and runs `spyhop checkpoints accept`.
