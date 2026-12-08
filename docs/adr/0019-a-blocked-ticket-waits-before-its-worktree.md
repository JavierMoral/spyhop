# A blocked ticket waits before its worktree

## Context

The prompt of the technical tasks told the agent to read the `is blocked by` and `depends on` links of the ticket and to stop when a linked ticket was not done. Spyhop created the worktree and started an agent only to find that out.

## Decision

Before it creates the worktree, the launcher reads the links of the ticket. When a link `is blocked by` or `depends on` points to a ticket whose status category is not done, the run stays pending with the reason `blocked_by_tickets`. It holds no agent slot, and the launcher reads the ticket again in each cycle. The run starts by itself when all those tickets are done.

## Consequences

- A blocked ticket costs one JIRA request in each cycle, and no worktree or agent.
- Spyhop checks the links only before the run starts. The prompt still tells the agent to stop when such a link appears during the work.
- Spyhop compares the inward descriptions of the links, not the names of the link types, because two link types of JIRA use "is blocked by".
