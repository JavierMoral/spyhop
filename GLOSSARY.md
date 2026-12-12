# Spyhop

A local daemon that watches the JIRA tickets of one person and, when the person moves a ticket to a start status, creates a worktree for it and runs Claude Code agents there, as a pipeline of steps and checkpoints.

Each term has one meaning. Use the term, not the words in _Avoid_. The decisions behind the terms are in [docs/adr/](docs/adr/).

## Language

### Core concepts

**Ticket**:
A JIRA issue of the person. Spyhop only reads it.
_Avoid_: "task" (a JIRA issue type, and **CLAUDE-TASK.md**), "issue" in prose

**Start status**:
A JIRA status that starts a **run** when a **ticket** enters it, for example `In Progress`. Set per **workflow** in `trigger_statuses`.
_Avoid_: "trigger" alone

**Workflow**:
The configuration for one JIRA issue type of one project: the **start statuses**, the repository, the prompt template, and the **pipeline**.

**Run**:
One attempt to do the work of a **ticket**, from the entry into a **start status** to a finished status (`COMPLETED`, `FAILED` or `CANCELLED`). A ticket has at most one active run. `spyhop retry` starts a new run on the same **worktree**.
_Avoid_: "job", "execution" (see **agent execution**)

**Daemon**:
The `spyhop run` process. As a systemd user service it is `spyhop.service`. In its **cycles** it polls JIRA, launches runs, supervises them and cleans up.
_Avoid_: "the service" when the process is meant, "the bot"

**Cycle**:
One iteration of the daemon. It supervises the runs and launches the pending ones. Every `application.polling_interval` seconds, a cycle also polls JIRA and cleans up. A **unit** or a `spyhop` command can wake the daemon earlier: that cycle only supervises and launches.
_Avoid_: "loop", "tick"

**Starting point**:
The time before which the daemon ignores the entries of tickets into a start status. The first poll only sets it, so a ticket moved before Spyhop started does not start a run. It is the first value of the watermark of the poller: each later poll moves the watermark forward.
_Avoid_: "cursor"

**Dry run**:
A mode (`application.dry_run`, on by default) in which Spyhop only logs what it would do. It keeps its own database.

### Pipelines

**Pipeline**:
The ordered **phases** of a workflow. Without `pipeline:`, it is `plan`, `plan_review`, `implement`, or only `implement` when `plan_review: false`.

**Phase**:
One item of a pipeline. Each phase has a **phase kind**. A run keeps the pipeline that it started with.

**Phase kind**:
What a phase is: an **agent phase**, an **approval phase**, a **command phase** or a **checks phase**. The kind sets who acts, whether the phase changes the branch, and what can repeat (ADR 0020).

**Agent phase**:
A phase that starts a new agent session with a goal that Spyhop knows: `plan`, in which the **plan agent** writes **CLAUDE-PLAN.md**, or `implement`, in which the **implementation agent** makes commits. Each goal is in the pipeline at most once, and `implement` exactly once. Written `agent: plan` or `agent: implement` in the configuration.

**Approval phase**:
A phase in which a person approves something before the run continues. Today a person approves only the plan, with `spyhop approve` or on the Orca board. Written `approval: plan` in the configuration.

**Command phase**:
A phase after `implement` in which a **turn** of the implementation agent runs a command from the configuration, for example `/code-review-loop`, over the commits of the implementation. It can change the branch. A pipeline can have more than one. Written `command:` in the configuration. Its turn has the kind `code_review`.
_Avoid_: "code review phase", because the command can do more than a review

**Checks phase**:
A phase that runs **checkpoints**. The checkpoints do not change the branch. With `on_fail: human`, a failure makes the run **wait**. With `on_fail: fix`, the implementation agent fixes the **findings**, and the checkpoints run again, for at most `rounds` **rounds**. Written `checks:` in the configuration.

**Pipeline step**:
`plan`, `plan_review` or `implement`: an **agent phase** or an **approval phase**. The configuration also accepts these names as the earlier forms of `agent:` and `approval:`. Not the same as a **step**.
_Avoid_: "step" alone, when a step of a unit could be meant

**Round**:
One pass of the checkpoints of a checks phase. Each round counts, also a round that a person or a change of the **inputs** starts.
_Avoid_: "iteration", "attempt"

### Agents

**Agent**:
A Claude Code session that does the work of a run: the **plan agent** or the **implementation agent**. A checkpoint is also a Claude Code subagent, but it is called a **checkpoint**.
_Avoid_: "Claude" (too specific), "bot"

**Plan agent**:
The agent that writes **CLAUDE-PLAN.md** before a person reviews it, on `agents.plan_model`. Only a pipeline with `plan_review` has a plan agent. Without it, the implementation agent writes the plan in its `full` turn.

**Implementation agent**:
The agent that implements the plan, makes local commits and writes **CLAUDE-RESULT.md**, on `agents.model`.

**Turn**:
One `claude -p` invocation of an agent, in its Claude session. The kind of the turn says why it runs: `plan`, `replan`, `implement`, `full`, `change`, `code_review`, `fix`, `answer`, `message`, `tests` or `continue`. A turn ends with an outcome: `done`, `question`, `lost`, `unfinished`, `unrun_tests` or `resume_failed`. After `unrun_tests`, a `tests` turn in the same session corrects the test commands of the result, and the run does not count a restart.
_Avoid_: "iteration", "call"

**Step**:
Work that Spyhop starts in its own **unit**: a **checkpoint** or a **turn**. Stored as a row of `step_runs`. A step whose run ended while it ran is `STOPPED`: Spyhop stops the unit of a turn, and lets a checkpoint end, because an exclusive one restores the worktree only at its end.
_Avoid_: "job", "task"; see **pipeline step**

**Usage limit**:
The limit of the Claude account that stops `claude -p` at once. A step that a usage limit stops starts again after 15 minutes; its result does not count.

**Unit**:
A systemd user unit that runs one step with `spyhop steps exec`, outside the control group of the daemon. Its name is fixed: `spyhop-checkpoint-<run id>-<step id>`.
_Avoid_: "process", "terminal" (old name of the column)

**Supervisor session**:
One interactive Claude session per worktree, in an Orca tab named `spyhop`, that tells the person about the events of the runs and runs Spyhop commands when the person asks. It changes no file.
_Avoid_: "supervisor" alone (also the class that supervises runs), "chat"

**Agent execution**:
One recorded Claude session of an agent, a checkpoint, the supervisor session or an eval, with its tokens and time, in `agent_executions`.

### Checkpoints

**Checkpoint**:
A Claude Code subagent, `checkpoint-<name>.md`, that verifies the work and gives a **verdict**.
_Avoid_: "check" alone, "validator"

**Verdict**:
`PASS` or `FAIL` of a checkpoint, for one `head`. A `PASS` without commands, or with a high or medium finding that the branch introduces, is a `FAIL`. A finding that is `pre_existing` does not count.

**Finding**:
A problem that a checkpoint reports, with a severity and a **proof**.

**Proof**:
A level from 1 to 5 of the evidence of a finding: 1 the agent says so, 2 it gives the `file:line`, 3 it follows the failure step by step, 4 a command shows it, 5 the agent saw it in the running portal. Spyhop lowers the severity of a finding whose proof is too low for it.

**Outcome (checkpoint)**:
The result of a checkpoint that runs steps: `reproduced`, `fixed`, `not_reproduced`, `not_fixed`, `met`, `partially_met`, `not_met` or `blocked`. `blocked` means the environment could not run the steps.
_Avoid_: confusing it with the outcome of a **turn**

**Inputs**:
What a checkpoint depends on: `ticket`, `base`, `code` and `head`. A verdict is for one fingerprint of its inputs. When the inputs change, the verdict is **stale** and the checkpoint runs again.

**Stale verdict**:
A verdict whose inputs changed since the checkpoint ran.

**Accepted checkpoint**:
A checkpoint whose last verdict in a checks phase is `FAIL` while the run goes past that phase, because a person accepted the failure with `spyhop accept`. `spyhop stats` counts them: a checkpoint that a person often accepts makes noise.

**Skipped checkpoint**:
A checkpoint that a person skipped for the rest of a run with `spyhop checkpoints skip`. It does not start in the next rounds of the run, and its `FAIL` does not count. Not the same as the checkpoints of a later stage that do not run after a `FAIL`.

**Escape**:
A review of another person or a CI failure on a pull request of a completed run, after the run finished: a problem that the pipeline did not find. `spyhop stats` counts the completed runs with an escape, by the time of the event.

### Waits

**Wait**:
The `WAITING_FOR_HUMAN` status of a run, with a reason: `plan_review`, `agent_question`, `unknown_state`, `agent_stalled`, `checkpoints_missing`, `checkpoints_failed` or `checkpoints_stale`. A pending run can also wait for disk space, for its **worktree script**, or for the tickets that block its ticket; it continues by itself. A wait holds no agent slot of `max_concurrent_agents`, except while a process of the run still runs: in `agent_stalled`, or for a turn or a checkpoint without a result in time.
_Avoid_: "block", "pause"

**Snooze**:
A delay of the decision about a wait, until a time. Then the supervisor session gets a reminder.

### Worktrees

**Worktree**:
The Git worktree of a ticket, where its agents work. Orca creates it, or the **worktree script**.

**Worktree script**:
An executable of the person (`repositories.<alias>.worktree_script`) that creates a worktree instead of Orca.

**Kept branch**:
The unmerged branch of a removed worktree. When the ticket is reopened, the new worktree continues from it.

**Cleanup blocked**:
The `CLEANUP_BLOCKED` status of the worktree of a closed ticket when Orca refuses to remove it, for example because of uncommitted changes. Spyhop tries again in the next cycles.

**Archive**:
The copies of the **CLAUDE-\*.md files** of removed worktrees, in `~/Documents/spyhop/worktrees/<KEY>/<worktree id>/`.

### Files of a worktree

**CLAUDE-\*.md files**:
The files that Spyhop and the agents write in a worktree, outside Git: **CLAUDE-TASK.md**, **CLAUDE-PLAN.md**, **CLAUDE-RESULT.md**, `CLAUDE-CHECKPOINTS.md` and `CLAUDE-CHECKPOINT-<name>.md`.

**CLAUDE-TASK.md**:
The instructions of a run for its agents: the ticket, the workflow, the pipeline and the rules. Spyhop writes it.

**CLAUDE-PLAN.md**:
The plan of a run: the plan agent writes it, or, without `plan_review`, the implementation agent in its `full` turn. The implementation agent reads only this file for the plan.

**CLAUDE-RESULT.md**:
The result that the implementation agent writes: the commits, the tests and their results, and the risks. Each turn of the implementation agent must write it again.

### Safeguards

**Guard**:
The `spyhop guard` hook that refuses each change, through the file tools, of a file that configures the code checks, such as the source formatter and the linters. Spyhop finds a change that a shell command made when it compares the fix rounds.

**Fact gate**:
An optional hook (`agents.fact_gate`) that refuses the first change of each existing file in a session, until the agent gives the facts about the file.

**Knowledge base**:
An optional store of findings of the person: the agent reads it with `knowledge.recall_command`, and Spyhop writes to it with `knowledge.write_script`.

### Verification

**World**:
An isolated place in `$TMPDIR/spyhop-verify/<id>/` where a real daemon runs real turns against a fake JIRA and a fake Orca. See `.claude/skills/verify/SKILL.md`.
_Avoid_: "sandbox", "test environment"

**Ledger**:
The report of what the runs of a world left behind. A leak in it fails the verification.

**Eval**:
An execution of one agent on a small repository with a known change, which `spyhop eval` grades against the expected result. For a checkpoint that runs a build tool, the case gives a **fake tool** in its place.

**Fake tool**:
A small, deterministic copy of a tool such as `gradlew` or `ant`, that an eval gives to a checkpoint instead of the real tool. See [ADR 0017](docs/adr/0017-an-eval-of-a-build-checkpoint-uses-fake-tools.md).
