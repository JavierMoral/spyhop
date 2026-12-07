---
name: verify
description: "Verify a Spyhop change end to end, after the unit tests: a real daemon runs a real Claude turn on its cheapest model in real systemd units, against a fake JIRA and a fake Orca, inside an isolated world. Use after a change to the launch, the worktrees, the units, the turns or the cleanup."
---

# Verify Spyhop

The unit tests fake JIRA, Orca, systemd and Claude, so they prove the logic and nothing about those seams. A change that touches a seam is unfinished until a run in a world proves it.

## Worlds

A world is the playground of one verification, in `$TMPDIR/spyhop-verify/<world id>/`:

- a scratch project with a commit on `master`, and a local bare repository as its `origin`;
- a fake JIRA (an HTTP server) and a fake `orca-ide`, which creates real Git worktrees;
- the XDG directories of Spyhop: its configuration, its database and its archive stay in the world.

The daemon is the `spyhop` of this checkout. The units that systemd starts for the steps run the same `spyhop`. Spyhop gives each unit the `SPYHOP_CONFIG` and `XDG_STATE_HOME` of the world, so the `spyhop` commands and hooks of the agent use the world, and git and gh keep their real configuration. The units run `claude` with your real HOME, because Claude Code needs its login, so their transcripts go to `~/.claude/projects/`. `cleanup` removes the transcripts of the world.

## Commands

Run them from the root of the checkout, with `uv run python -m verify`:

| Command | What it does |
| --- | --- |
| `basic [WORLD]` | Creates a world (or uses WORLD), runs the basic scenario, stops the world, and writes the ledger. Exit 1 on a failure or a leak. |
| `world` | Creates a world and prints its id. |
| `start WORLD` / `stop WORLD` | Starts or stops the fake JIRA and the daemon of the world. |
| `ticket WORLD KEY SUMMARY DESCRIPTION` | Adds a `Task` ticket in `To Do`. Use the `VFY` project. |
| `move WORLD KEY STATUS` | Moves a ticket to `To Do`, `In Progress` or `Done`. |
| `sh WORLD COMMAND...` | Runs a command with the environment of the world, for example `spyhop status --all`. |
| `ledger WORLD` | Writes a new `LEDGER-<n>.md` with what the runs left behind. Exit 1 on a leak. |
| `cleanup WORLD` / `cleanup --all` | Stops the world and its units, and removes its directory and its transcripts. |

The basic scenario moves `VFY-1` to `In Progress`. Then it waits until one Haiku turn commits `hello.txt` and the run completes. Then it closes the ticket and waits until Spyhop removes the worktree, keeps the unmerged branch and archives the `CLAUDE-*.md` files. It takes some minutes.

The first poll of the daemon only sets the starting point. Move a ticket only after the daemon polled JIRA once: the requests are in `<world>/jira/requests.jsonl`.

## Evidence

- Drive Spyhop from its entry point: a ticket in the fake JIRA. A script that calls an internal function proves that function, not Spyhop.
- Assert on deterministic observables: the status of the run in the database, the commits of the branch, `<world>/orca/calls.jsonl`, the files of the archive. The wording of the model never decides the verdict.
- Quote the model from the transcripts, to show that the cheap model ran.
- Read `<world>/logs/daemon.log` when a run fails.

## The ledger

Run `ledger` after the last run of a world, and before `cleanup`. It counts only what it can tie to the world:

- **(a) Processes:** the daemon and the fake JIRA of the world stopped.
- **(b) Git:** the refs of `origin` did not change, because Spyhop never pushes. The commits of each branch.
- **(c) Worktrees:** each Git worktree agrees with the database, and no directory stays without a worktree.
- **(d) Units:** no unit of a step of the world still runs.
- **(e) JIRA:** each request only reads, because Spyhop never changes a ticket.
- **(f) Host:** the real database and archive of Spyhop do not know a `VFY` ticket. The Claude transcripts of the world are listed.
- **(g) Tools:** no agent of the world called an MCP tool. The agents use your real HOME, so they get your MCP servers and claude.ai connectors, such as a JIRA connector, and a call to one of them leaves the world.

A failed proof or a leak is a finding: report it with the ledger. Do not change the ledger to make it pass.
