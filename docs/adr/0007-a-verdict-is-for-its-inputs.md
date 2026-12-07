# A verdict is for its inputs

## Context

After a fix, running every checkpoint again costs time and tokens. A verdict on old code must not count for new code.

## Decision

Each checkpoint declares its inputs: `ticket`, `base`, `code` and `head`. A verdict is for one fingerprint of its inputs. After a fix, the failed checkpoints and the checkpoints whose inputs changed run again; a `PASS` whose inputs did not change stays.

The `code` input changes only when a commit changes a file that is not a test: Spyhop leaves out the `test`, `tests` and `testIntegration` directories and the `*-test` modules.

## Consequences

- A checkpoint that reads only the production code, such as `security`, uses `inputs: [base, code]`, so a fix that changes only tests does not run it again.
- After a change of the ticket, the failed checkpoints run again.
