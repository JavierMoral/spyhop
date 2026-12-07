# The first poll only sets the starting point

## Context

When Spyhop starts for the first time, the person can already have tickets in a start status.

## Decision

The first poll only sets the starting point. Spyhop ignores the tickets that entered a start status before it. To start a run for such a ticket, the person moves it out of the start status and back in.

## Consequences

- A new installation starts no run by surprise.
- The verify world waits for the first poll of the daemon before it moves its ticket.
