# A unit gets the configuration and state of Spyhop

## Context

systemd starts a unit with the environment of the user manager, not of the daemon (ADR 0002). When the daemon uses another configuration or state, for example with `SPYHOP_CONFIG`, the `spyhop` commands and hooks in the unit used the configuration and state of the person: in a verify world, an agent asked the real JIRA for a world ticket.

## Decision

`systemd-run --setenv=NAME` gives each unit `SPYHOP_CONFIG` and `XDG_STATE_HOME`, when the daemon has them. A name without a value copies the value, so the value is not in the command line.

## Considered alternatives

- Also give `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_DOCUMENTS_DIR`: rejected. Every program in the unit reads them: git and gh read their configuration from `XDG_CONFIG_HOME`, and the units need none of the other two.

## Consequences

- A `spyhop` command of an agent finds the credentials file through `service.env_file` of the configuration, not through `XDG_CONFIG_HOME`.
- The hooks of the agent, such as the agent state and the fact gate, write to the state of the daemon.
