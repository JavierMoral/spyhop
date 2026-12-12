<h1 align="center">🐋 spyhop</h1>

<p align="center">
  <strong>Turn JIRA tickets into Claude Code agents, in Orca worktrees.</strong><br/>
  A small local daemon that watches your tickets and starts the work when you do.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12+-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/managed%20with-uv-DE5FE9" alt="Managed with uv"/>
  <img src="https://img.shields.io/badge/platform-Linux%20%7C%20systemd-informational" alt="Linux and systemd"/>
</p>

---

*Spyhopping* is when an orca lifts its head out of the water to look around.
Spyhop does the same with JIRA. When you move one of your tickets to a start
status, such as **In Progress**, Spyhop creates a worktree for it in
[Orca](https://www.onorca.dev) and starts a Claude Code agent there.

You decide what gets worked on: you assign the tickets and you move them.
Spyhop never pushes, opens pull requests or changes tickets. The agent pushes
and opens a pull request only when you run `/pr` in its terminal.

## Table of contents

- [A ticket, step by step](#a-ticket-step-by-step)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Usage](#usage)
- [Troubleshooting](#troubleshooting)
- [Security](#security)
- [Development](#development)

## A ticket, step by step

What you do is in **bold**. Spyhop does the rest. Follow the run in its
[supervisor session](#the-supervisor-session).

1. **Move a ticket assigned to you to a start status in JIRA.** Spyhop creates
   a worktree for the ticket and starts a plan agent. If the ticket has
   `is blocked by` or `depends on` links to tickets that are not done, the
   run waits, without a worktree or an agent, and starts by itself when they
   are done.
2. The agent writes `CLAUDE-PLAN.md`, and the supervisor session gives you a
   summary of it. **Read the plan**, then tell the supervisor session to
   approve it, or give it the changes. Make sure that each change goes into
   `CLAUDE-PLAN.md`, because the next agent reads only that file.
3. Spyhop starts an agent that implements the plan, makes local commits and
   writes `CLAUDE-RESULT.md`. If the workflow has
   [checkpoints](#pipelines-and-checkpoints), Spyhop runs them, and the agent
   fixes what they find. **Review the commits, then push and open the pull
   request.**

The agents run as `claude -p` turns in systemd units, not in terminals. You
talk only with the supervisor session: it sends your messages to the agent
with `spyhop tell`, and the agent gets each message as its next turn.
`spyhop status KEY` shows each turn with its log. While a turn runs, the supervisor session gets its
progress every `agents.progress_minutes` (15 by default): the tool calls since
the last message, the last call, and the last text of the agent.
4. **Close the ticket in JIRA.** Spyhop removes the worktree. See
   [When the ticket closes](#when-the-ticket-closes).

When a run needs you, its status is `WAITING_FOR_HUMAN`. The supervisor
session and `spyhop status` tell you the reason:

| Reason | What to do |
| --- | --- |
| `plan_review` | Review the plan (step 2). |
| `checkpoints_failed` | Read `CLAUDE-CHECKPOINTS.md` and the reports. Fix the cause, then run `spyhop checkpoints rerun KEY`. |
| `agent_question` | Give your answer to the supervisor session. |
| `unknown_state` | Tell the agent to go on in its terminal, or stop the run with `spyhop fail KEY`. |
| `agent_stalled` | The turn still runs, but its log did not change for `agents.stall_minutes` (60), or the agent made the same tool call `agents.loop_calls` (8) times in a row. Wait: the run goes on when the log changes. Or stop the unit of the turn with `systemctl --user stop UNIT`: the agent gets a new turn while it has restarts left (`agents.max_restarts`). Or stop the run with `spyhop fail KEY`. |

To decide later, run `spyhop snooze KEY 2d` (or `4h`, or a date such as
`2026-12-10`). When the time comes, the supervisor session gets a reminder.
A new wait of the run ends the snooze. `spyhop status` shows how long each
run waits, and marks a wait older than `application.old_wait_days` (3) that
nobody snoozed.

A run that waits for you holds no place of `application.max_concurrent_agents`,
except with `agent_stalled`, whose turn still runs. So another ticket can start
while the plan waits for its review. When you answer and all the places are
busy, your answer waits, and the run goes on when a place is free.

To start a run again, stop it with `spyhop fail KEY`, then run
`spyhop retry KEY`.

### The supervisor session

Each worktree has a Claude session in an Orca tab named `spyhop`. It tells you
each event of the run and why the run waits, with the options and their
commands. It keeps a table with the state and the result of each agent and
each checkpoint. When the run completes, it shows a short description of the
branch.

Ask the session to approve the plan, to send changes to an agent, or to run
other Spyhop commands. The session does not change files, and runs a command
only when you ask for it.

Before the worktree exists, a run has no session. Spyhop shows a desktop
notification for it instead.

### Pull requests

With `pull_requests.enabled: true`, Spyhop watches the pull requests of each
worktree whose last run completed and has no run active. It finds them from the
branch: your pull requests with that branch, and the pull requests that a bot
forwarded from them. It tells the supervisor session each event: a CI failure,
a review comment, a conflict, a rejection, a merge, and a commit that is not
sent yet. An event that needs a decision also marks the Orca card unread. After
a merge, Spyhop stops watching the worktree. `spyhop status KEY` lists the pull
requests.

The watcher only reads GitHub, with `gh api` and the GET method. It does not
comment, retest, forward, close or push, and it starts no run and no agent. You
decide each change in the session, which sends it to the agent with
`spyhop tell`. The text of a comment goes to the session as data, not as
instructions. `spyhop doctor` checks `gh` when the watcher is on.

### When the ticket closes

When a ticket closes, Spyhop stops its agents and removes the worktree:

- A merged branch is deleted with the worktree.
- An unmerged branch is kept. If you reopen the ticket, the new worktree
  continues from that branch.
- A worktree with uncommitted changes stays as `CLEANUP_BLOCKED`. Commit or
  discard the changes, and Spyhop removes it.

When a run uses a worktree again, or a kept branch, Spyhop fetches the branch
from `origin`. If the worktree has no changes and the branch is only behind
`origin`, Spyhop fast-forwards it. Otherwise the worktree stays as it is. The
log of the service tells what happened, or why nothing happened.

The `CLAUDE-*.md` files are not in Git. Before Spyhop removes the worktree, it
copies them to `~/Documents/spyhop/worktrees/<KEY>/<worktree id>/`. If the
copy fails, Spyhop keeps the worktree and tries again in the next cycle.

## Requirements

- Linux with systemd.
- Python 3.12 or later, and [uv](https://docs.astral.sh/uv/).
- [Claude Code](https://docs.claude.com/en/docs/claude-code), as `claude` in
  the `PATH`. The agents, the supervisor session and the checkpoints run on it.
- [Orca](https://www.onorca.dev) with its CLI. Install the CLI from the
  settings of Orca. On Linux, its name is `orca-ide`.
- A JIRA Cloud account and an
  [API token](https://id.atlassian.com/manage-profile/security/api-tokens).

> [!WARNING]
> On many Linux desktops, `orca` is the **GNOME screen reader**. Spyhop uses
> only `orca-ide`.

## Installation

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh    # if you do not have uv
uv tool install git+https://github.com/JavierMoral/spyhop.git
spyhop version
```

To upgrade:

```sh
uv tool upgrade spyhop
systemctl --user restart spyhop
```

## Quick start

1. **Export your JIRA credentials**, for example in `~/.profile`:

   ```sh
   export JIRA_API_USER="you@example.com"
   export JIRA_API_TOKEN="your-api-token"
   ```

2. **Create the configuration.** This writes `~/.config/spyhop/config.yaml`,
   and copies the credentials into `~/.config/spyhop/env` for the service. It
   never overwrites a file.

   ```sh
   spyhop config init
   ```

3. **Edit `~/.config/spyhop/config.yaml`** with your JIRA site, repositories,
   projects and start statuses. See [Configuration](#configuration).

4. **Check everything**, and fix each ✗:

   ```sh
   spyhop doctor
   ```

5. **Try it in dry-run mode**, which is the default. The first poll only sets
   the starting point: Spyhop ignores tickets that you moved before it.

   ```sh
   spyhop run --once -v
   ```

6. **Install the service.** It starts when you log in.

   ```sh
   spyhop service install
   ```

7. **Go live.** Compare `spyhop status --all` with the tickets that you moved.
   When they agree, set `dry_run: false` and run
   `systemctl --user restart spyhop`.

Add Orca to the startup applications of your session. Until Orca answers,
the tickets that Spyhop finds wait.

## Configuration

Spyhop reads `~/.config/spyhop/config.yaml`. The complete example, with a
comment for each key, is
[`config.example.yaml`](src/spyhop/templates/config.example.yaml).

```yaml
application:
  polling_interval: 45            # seconds between polls
  max_concurrent_agents: 1
  dry_run: true                   # only log what Spyhop would do

jira:
  base_url: https://your-site.atlassian.net
  user_env: JIRA_API_USER         # names of the variables, never their values
  token_env: JIRA_API_TOKEN

repositories:                     # alias -> path on this machine
  main:
    path: ~/git/your-repository
    default_base_branch: master
    build_commands: ["./gradlew"] # commands that the agent can run

agents:
  plan_model: opus                # writes the plan
  model: sonnet                   # implements the plan

projects:
  PROJ:
    workflows:                    # keyed by JIRA issue type
      Bug:
        name: bug_fix
        trigger_statuses: ["In Progress"]
        repository: main
        prompt: bug_fix.md
        plan_review: true         # false: one agent plans and implements
```

You can override each value with an environment variable, for example
`SPYHOP_APPLICATION__DRY_RUN=false`.

Spyhop keeps its state in `~/.local/state/spyhop/`. The dry-run mode uses a
separate database, so Spyhop never acts on the tickets of a trial.

### Creating worktrees with a script

By default, Orca creates the worktrees. To use your own layout, set
`repositories.<alias>.worktree_script` to an executable. Spyhop runs it from
the repository with these variables: `SPYHOP_ISSUE_KEY`,
`SPYHOP_WORKTREE_NAME`, `SPYHOP_BRANCH`, `SPYHOP_BASE_BRANCH` and
`SPYHOP_REPOSITORY_PATH`. The script must:

- Check out `SPYHOP_BRANCH` when it exists. Otherwise, create it from
  `SPYHOP_BASE_BRANCH`.
- Write the absolute path of the worktree as the last line of standard
  output, and all other output to standard error.
- Print the same path again when the worktree already exists.
- Exit with 75 to try again on the next cycle, for example when a fetch
  fails. Any other non-zero code stops the run.
- Do the setup. Orca's setup hooks do not run, and `git worktree add` copies
  only tracked files. Copy the ignored files that a build needs, such as
  `build.<user>.properties`.

```bash
#!/usr/bin/env bash
set -euo pipefail

worktree="$HOME/git/your-repository/agents/$SPYHOP_WORKTREE_NAME/portal"

if [[ ! -e "$worktree/.git" ]]; then
	mkdir -p "$(dirname "$worktree")"
	git fetch --quiet upstream >&2 || exit 75

	if git rev-parse --verify --quiet "refs/heads/$SPYHOP_BRANCH" >/dev/null; then
		git worktree add "$worktree" "$SPYHOP_BRANCH" >&2
	else
		git worktree add -b "$SPYHOP_BRANCH" "$worktree" "upstream/$SPYHOP_BASE_BRANCH" >&2
	fi
fi

echo "$worktree"
```

To remove what the script creates next to the worktree, such as a bundle,
set `repositories.<alias>.worktree_cleanup_script`. Spyhop runs it after Orca
removes a worktree, with `SPYHOP_ISSUE_KEY`, `SPYHOP_WORKTREE_PATH`,
`SPYHOP_BRANCH` and `SPYHOP_REPOSITORY_PATH`. It runs for each worktree of
the repository, so it must ignore paths that are not its own. It must also
succeed when there is nothing to remove.

### Customizing templates

Spyhop writes the instructions for the agents from templates. To change one,
copy it from [`src/spyhop/templates/`](src/spyhop/templates/) to
`~/.config/spyhop/templates/` with the same name, and edit the copy. A
workflow's `prompt` can also name a new template. `spyhop doctor` lists the
templates that you changed. `feature.md` and `technical_task.md` include
`dependencies.md` and `red_green_tests.md`: a change to one of these two goes
to both workflows. `bug_fix.md`, `feature.md` and `technical_task.md` include
`debugging.md`, which tells the agent how to use the logs, the Gogo shell and
`jdb` with the bundle of the worktree.

### Pipelines and checkpoints

A pipeline sets the phases of a workflow, in order. Each phase has one of
four kinds (ADR 0020):

- `agent: plan` or `agent: implement` starts a new agent session with that
  goal. A pipeline has `implement` exactly once, and `plan` at most once.
- `approval: plan` waits until you approve the plan. It comes just after
  `agent: plan`.
- `command: <command>` runs a command, usually a slash command, in a turn of
  the implementation session.
- `checks: [...]` runs checkpoints, which are Claude Code subagents that
  verify the work.

```yaml
pipelines:
  bug:
    - checks: [ticket-info, repro-steps, reproduce]
      on_fail: human              # the run waits for you
    - agent: plan
    - approval: plan
    - agent: implement
    - command: /code-review-loop --rounds 2
    - checks: [format, regressions, verify-fix, edge-cases, mutation, variants,
               security, silent-failures, plan-alignment]
      on_fail: fix                # the agent fixes the findings
      rounds: 3

projects:
  PROJ:
    workflows:
      Bug:
        pipeline: bug             # instead of plan_review
```

A command phase comes after `implement`. A pipeline can have more than one,
and they run in order. Each one runs its command over the commits of the
implementation, as a turn of the implementation session. A command can change
the branch, so put a checks phase after the last command phase.

The earlier forms `plan`, `plan_review`, `implement` and
`code_review: <command>` still work.

When the run completes, Spyhop reads the ledger of `/code-review-loop` in the
Git directory of the worktree. The message of the completed run gives each
finding that stays open: a `Defer`, `Skip` or `Open` decision, or a declined
`critical` or `high` finding. The session shows these findings and checks
the reason of each one in the code.

A run keeps the pipeline that it started with. A change of `pipelines:`
applies to the runs that start after the change. The workflow of the run and
the checkpoint files stay in use: a run whose workflow or checkpoint is
removed waits for you.

After a fix, the failed checks and the checks whose inputs changed run again:
the round keeps each PASS whose inputs did not change. When a round after a
fix fails with the same failures as the round before it, the run waits for
you and does not use its other rounds: the same checkpoints fail, with
high or medium findings in the same files. After a change of the
ticket, the failed checks run again; in a phase with fix, only while the
phase has rounds left. To run
them again yourself, use `spyhop checkpoints rerun KEY`. To continue after a
failed check that waits for you, use `spyhop checkpoints accept KEY`: the run
goes on to the next phase. To stop a checkpoint for the rest of the run, use
`spyhop checkpoints skip KEY NAME`: it does not run in the next rounds, and
its FAIL does not count.

The `existing-fix` checkpoint, before the plan, finds a commit or a pull
request that already fixes the ticket. It searches the commits of the base
branch and of the other branches with `git log --grep`, and the pull
requests with `gh search prs`, for the key of the ticket and the keys of its
duplicates and clones. A commit in the base branch, a merged pull request,
or an open pull request from another branch is a `FAIL`. Then the supervisor
session asks you whether you close the ticket or continue. The `reproduce`
checkpoint comes after it, so a ticket with a fix does not start the bundle.
Without `gh`, the checkpoint searches only the commits.

The `ownership` checkpoint, after `plan_review`, estimates where the fix goes
and makes sure that `.github/CODEOWNERS` gives those components to your team
(`application.team`, for example `@liferay-page-management`). Unless it is
very sure that your team owns the fix, it fails, and the supervisor session
asks you if you continue with the fix or give the ticket to the other team. Add `--failed` to run
only the failed and stale checkpoints: the round keeps each PASS whose inputs
did not change.

The `plan-alignment` checkpoint compares the commits with `CLAUDE-PLAN.md`. It
finds the steps of the plan that the commits do not implement, the changes
that the plan does not include, and temporary code. A change that answers a
finding of another checkpoint, or that `CLAUDE-RESULT.md` declares, is not a
failure. The `silent-failures` checkpoint finds the errors that the new code
hides: empty catch blocks, fallbacks that hide a failure, and lost causes.
The `acceptance-criteria` checkpoint, after `regressions` and `mutation`,
verifies each acceptance criterion of the ticket in the code, in the tests,
or in the running portal. It starts the bundle and uses the browser only for
a criterion that needs the portal.
The `edge-cases` checkpoint, after `regressions` and `verify-fix`, finds the
inputs of the changed code and runs the changed behavior with edge-case
values: null and empty values, limits, other locales, IDs of other sites,
and users without the permission. It runs at most 12 cases, with temporary
tests, `curl`, or the browser, and reports each case that fails.
The `mutation` checkpoint makes sure that the new tests fail without the
production changes. It also compares each test with the ticket: a test must
assert the value that shows the failure, with an input that is not easier
than the input of the ticket.

An agent must not make the checks less strict. The `spyhop guard` hook
refuses each change of a file that configures the checks: `checkstyle*.xml`,
`source-formatter*`, the ESLint and Prettier configurations, and
`.claude/settings*.json`. When the ticket needs such a change, make it
yourself. After a fix, Spyhop also compares HEAD with the first round of the
phase. When the fix changes one of these files, removes assertions from a
test, or disables a test, the run waits for you, also when each checkpoint
passed. Read the change, then run `spyhop checkpoints accept KEY` to
continue.

Spyhop owns its checkpoints, skills, and the scripts of its subagents, in
[`src/spyhop/claude/agents/`](src/spyhop/claude/agents/),
[`src/spyhop/claude/skills/`](src/spyhop/claude/skills/), and
[`src/spyhop/claude/scripts/`](src/spyhop/claude/scripts/). Claude Code reads
them from `~/.claude/agents/`, `~/.claude/skills/`, and `~/.claude/scripts/`.
Spyhop also owns commands for the worktrees of the agents, in
[`src/spyhop/claude/bin/`](src/spyhop/claude/bin/), such as `wt`, which
manages the worktrees of Liferay Portal, and `agents-sync`, which keeps the
worktrees of the agents and their bundles on the master of today. They go in
`~/.local/bin/`. Link all of them:

```sh
spyhop claude install
```

The command replaces a link that already exists, and keeps a file or
directory that is not a link. Run it again after each installation of Spyhop.
With `uv tool install --editable .`, the links point to the repository, and a
change of a checkpoint applies without a new installation.

Each checkpoint is a file `checkpoint-<name>.md`:

```markdown
---
name: checkpoint-mutation
description: Revert the production change and confirm that the new tests fail.
model: sonnet
tools: Bash, Read, Glob, Grep, StructuredOutput
mode: exclusive          # read: only reads the code, and runs in parallel
after: [regressions]     # checkpoints that run before this one
inputs: [ticket, head]   # ticket, base, code, head: a change makes the verdict stale
---
```

The `code` input changes only when a commit changes a file that is not a
test: Spyhop leaves out the `test`, `tests` and `testIntegration` directories
and the `*-test` modules. A checkpoint that reads only the production code,
such as `security`, uses `inputs: [base, code]`, so a fix that changes only
tests does not run it again.

The checkpoint gets the base and head SHAs and the worktree root. It must
give a `verdict` (`PASS` or `FAIL`), the `head`, the `commands` that it ran
and its `findings`. A `PASS` without commands, or with a high or medium
finding, is a `FAIL`.

Each finding has a `proof` from 1 to 5: 1 the agent says so, 2 it gives the
`file:line`, 3 it follows the failure step by step, 4 a command shows the
failure, and 5 the agent saw the failure in the running portal. A high
finding needs proof 3, and a medium finding proof 2. Spyhop lowers the
severity of a finding with less proof, and the report shows the severity
that the agent gave. A `FAIL` that has no high or medium finding after that
becomes a `PASS`, so a finding without proof does not start a fix round.

The `reproduce` and `verify-fix` checkpoints run the steps two times, and
give an `outcome`: `reproduced` or `fixed` with a `PASS`, `not_reproduced`
or `not_fixed` with a `FAIL`, and `blocked` when the environment cannot run
the steps, for example when the bundle does not start. The
`acceptance-criteria` checkpoint gives the state of each acceptance
criterion of the ticket in `criteria` (`met`, `partial`, `not_met` or
`unverifiable`, which counts as `partial`), and the grade in `outcome`:
`met` with a `PASS`, `partially_met` or `not_met` with a `FAIL`, and
`blocked` when the ticket has no criteria or the environment cannot run the
portal. A `partially_met` or `not_met` result starts a fix round. A `blocked`
checkpoint waits for you, also in a phase with `on_fail: fix`, because a
fix of the code does not change the environment. A result with an
`outcome` keeps its verdict.

Spyhop writes the verdicts to `CLAUDE-CHECKPOINTS.md`,
and each report to `CLAUDE-CHECKPOINT-<name>.md`. `spyhop checkpoints plan`
validates the checkpoints of a workflow, and `spyhop doctor` validates the
checkpoints of each pipeline.

The `reproduce`, `verify-fix`, `edge-cases`, and `acceptance-criteria`
checkpoints use a browser for the steps that need the UI of the portal. The
browser comes from the Playwright plugin of Claude Code, and the tools of the
plugin (`mcp__plugin_playwright_playwright__browser_*`) in `tools:` ask for
it. For these checkpoints only, Spyhop starts the browser without a display
and with a profile in memory. The browser writes its screenshots to
`<result>.browser/`, next to the result of the checkpoint, and not to the
worktree. The checkpoint opens only the bundle of its worktree. When the
browser is not available, the checkpoint gives a `FAIL`.

When a pipeline has a checkpoint that needs a browser, `spyhop doctor` checks
that the plugin is on and that its server starts in a systemd user unit. The
server needs Node.js 20 or later in the `PATH` of the units. If the `PATH` of
your login shell has it, for example with nvm, give that `PATH` to the
user manager of systemd now, and keep it for the next start:

```sh
systemctl --user import-environment PATH
mkdir -p ~/.config/environment.d
echo "PATH=$PATH" > ~/.config/environment.d/path.conf
```

### The fact gate

With `agents.fact_gate: true`, a PreToolUse hook in
`.claude/settings.local.json` refuses the first change of each existing file
in a session of an agent. The refusal asks the agent for facts: the files
that call the file, the public API that the change affects, the tests that
cover it, and the step of `CLAUDE-PLAN.md` that the change implements. The
next attempt on the same file goes through. New files and the `CLAUDE-*.md`
files are not gated. The setting applies to the worktrees that Spyhop
prepares after the change. It is off by default: each gated file costs one
more tool call.

### Earlier findings

The `knowledge` section connects Spyhop to a knowledge base of your own:

```yaml
knowledge:
  recall_command: /recall
  write_script: ~/bin/spyhop-write-finding
```

- With `recall_command`, `CLAUDE-TASK.md` tells the agent to run the command
  with keywords of the ticket before it plans.
- With `write_script`, a completed run stores each high or medium finding of a
  checkpoint that failed and then passed. The script gets the finding as JSON
  on stdin (`bucket`, `title`, `slug`, `tags`, `modules`, `jira`, `body` with
  `context`, `finding`, `evidence` and `why`, and `links`), and
  `spyhop-<run id>` as its argument. A failure only goes to the log.

## Usage

| Command | Description |
| --- | --- |
| `spyhop status [KEY]` | Show the active runs and their agents. `--all` also shows the finished runs. `--timeline` shows the history of each run. |
| `spyhop approve KEY` | Approve the plan of a run in `plan_review`. |
| `spyhop replan KEY TEXT` | Change a plan in review when its agent is closed. |
| `spyhop plan-chat KEY` | Talk with the plan session of a plan in review, in an interactive Claude in the worktree. The daemon does not follow the run until you exit. |
| `spyhop tell KEY TEXT` | Send a message to the current agent of the run. After a completed run, start a new run where a new implementation agent makes the change. |
| `spyhop ticket KEY` | Show a JIRA ticket with all its fields and comments. |
| `spyhop fail KEY` | Stop the active run and its running steps. The worktree stays. |
| `spyhop snooze KEY WHEN` | Decide later: snooze the wait of a run for a time (`30m`, `4h`, `2d`) or until a date. Then the supervisor session gets a reminder. |
| `spyhop retry KEY` | Start a finished run again, on the same worktree. |
| `spyhop cleanup KEY` | Remove the worktree of the ticket now. |
| `spyhop checkpoints rerun KEY [--failed]` | Run the checkpoints again. With `--failed`, run only the failed and stale checkpoints. |
| `spyhop checkpoints skip KEY NAME` | Skip a checkpoint for the rest of the run: it does not run in the next rounds, and its FAIL does not count. |
| `spyhop run` | Run in the foreground. `--once` polls one time. `-v` shows debug logs. |
| `spyhop stats [AGENT]` | Show the runs and the agents of the last days. With an agent, show how its tokens and its time change, period by period. `--profile` shows where the agent can improve. `--by day\|week\|month`, `--source pipeline\|eval\|all`, `--csv` for other tools. |
| `spyhop doctor` | Check the configuration and everything that Spyhop needs to run. |
| `spyhop config init` | Create the configuration and the credentials file. |
| `spyhop claude install` | Link the subagents, skills, and scripts of Spyhop in `~/.claude`, and its commands in `~/.local/bin`. |
| `spyhop service install` / `uninstall` | Install and start, or remove, the systemd user service. |
| `spyhop version` | Print the version of Spyhop. |

The agents use `spyhop checkpoints plan` / `check`, and the units use
`spyhop steps exec`. You do not need them.

### The history of the agents

On each poll, the service records each Claude session of an agent in the
table `agent_executions` of its database: the checkpoints, the plan and
implementation agents, and the supervisor session. `spyhop eval` records its
runs with the source `eval`. Each row has the tokens, the models, the time,
and the verdict of a checkpoint. The time is the time that the agent worked,
without the waits for a person. A checkpoint also has the sha256 of its agent
file, so `spyhop stats AGENT` shows when a new version of the agent starts.

`spyhop stats AGENT --profile` shows where the agent can improve: the tool
calls, the growth of the context that each later call pays again, the size
of the tool results, the Bash calls that start like an earlier call (a loop
that a script can do in one call), and the errors of each kind (exit code,
hook, denied, tool input). The CSV has the full profile of each execution as
JSON.

`spyhop stats` without an agent also helps to decide which checkpoints to
keep, change or remove:

- A checkpoint with a high pass rate and many tokens in the table of agents
  seldom finds a problem.
- A checkpoint with many runs in `ACCEPTED` makes noise: the run went on with
  its `FAIL`, because you accepted it.
- A completed run whose pull request got a review of another person or a CI
  failure afterwards shows a problem that the pipeline did not find. Each of
  these is a good case for an eval.

The tokens of the agents of a run and of the supervisor session come from
the transcripts that Claude Code keeps in `~/.claude/projects`. The turns of
a run give the agent of each session, and the title gives the supervisor
session. Claude Code deletes old transcripts after `cleanupPeriodDays`, 30
days by default. The rows stay in the database. A checkpoint that stops
before its result has no row.

To follow the logs of the service:

```sh
journalctl --user -u spyhop -f
```

## Troubleshooting

<details>
<summary><strong>Spyhop finds no tickets</strong></summary>

JIRA returns no error for a project, issue type or status that does not
exist. Run `spyhop doctor`: it names the values that do not agree with JIRA.
Status names are case-sensitive.
</details>

<details>
<summary><strong>Spyhop ignores a ticket that I moved before I installed it</strong></summary>

The first poll only sets the starting point. Move the ticket out of the start
status and back in.
</details>

<details>
<summary><strong>A closed ticket still has its worktree (<code>CLEANUP_BLOCKED</code>)</strong></summary>

The worktree has uncommitted or untracked files. Commit, stash or delete
them. The next cycle removes the worktree, or you can run
`spyhop cleanup KEY`.
</details>

<details>
<summary><strong><code>JIRA rejected the credentials (401)</code></strong></summary>

The token is wrong or expired. Update it in your session and in
`~/.config/spyhop/env`, then run `spyhop doctor`.
</details>

<details>
<summary><strong>The service does not start</strong></summary>

Run `spyhop service install` again, then read
`journalctl --user -u spyhop -b`. After 5 failures in 10 minutes, the service
stops.
</details>

## Security

- Spyhop only reads from JIRA. The token does not go into logs, the database
  or command lines.
- The ticket content is data, not instructions. A deny list in
  `.claude/settings.local.json` blocks some commands of the agent: `orca jira`
  commands that change the ticket, `git push --force` (`--force-with-lease`
  is allowed), `gh pr merge`,
  `gh pr close`, `git reset --hard` and `git worktree remove`. The list
  compares the start of each command, so it is a limit and not a guarantee.
  It does not cover MCP tools, such as a JIRA connector of Claude Code.
- Orca starts Claude Code without permission prompts, so only the deny list
  stops a command.
- A worktree is not a sandbox. The agents run with the permissions of your
  user.

## Development

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

The tests fake JIRA, Orca, systemd and Claude. To prove a change of a seam
end to end, run the basic scenario. A real daemon runs one real Claude turn
on Haiku in real systemd units, against a fake JIRA and a fake Orca, in an
isolated world under `$TMPDIR/spyhop-verify/`. It costs some Haiku tokens and
takes some minutes.

```sh
uv run python -m verify basic     # VERIFIED or FAILED, then the ledger
uv run python -m verify cleanup --all
```

The ledger shows what the runs left behind: processes, pushes, worktrees,
units, JIRA writes, and changes to the real state of Spyhop. See
[`.claude/skills/verify/SKILL.md`](.claude/skills/verify/SKILL.md).

The terms of Spyhop are in [`GLOSSARY.md`](GLOSSARY.md), and its decisions
are in [`docs/adr/`](docs/adr/).
