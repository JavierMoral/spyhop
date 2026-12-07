# Spyhop only reads JIRA and never pushes

## Context

Spyhop starts agents that change code on the machine of the person. The person decides what gets worked on: the person assigns the tickets and moves them.

## Decision

- Spyhop only reads JIRA. It does not change a ticket, and the API token does not go into logs, the database or command lines.
- Spyhop never pushes and never opens a pull request. The agent pushes only when the person asks for it.
- The pull request watcher only reads GitHub, with `gh api` and the GET method. It does not comment, retest, forward, close or push, and it starts no run.

## Consequences

- The text of a ticket or of a comment goes to the agents and to the supervisor session as data, not as instructions.
- The deny list of `.claude/settings.local.json` blocks some commands of the agent, but it compares only the start of each command and does not cover MCP tools. It is a limit, not a guarantee.
- The ledger of a verify world fails on a push or on a JIRA request that is not a read.
