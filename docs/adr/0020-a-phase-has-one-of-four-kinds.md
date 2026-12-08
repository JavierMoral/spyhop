# A phase has one of four kinds

## Context

A pipeline has the pipeline steps `plan`, `plan_review` and `implement`, checks phases, and a code review phase. `validate_pipeline` gives each one its own rules: each pipeline step at most once, `implement` exactly once, `code_review` at most once, and each checkpoint at most once in the pipeline.

The code review phase is the only phase that runs a command from the configuration. Some commands check the branch and also change it. For example, `/pr-check` of liferay-portal rebases the branch, commits the format and the generated output, and needs a session that fixes what it finds. Such a command cannot be a checkpoint, and a second `code_review` phase is refused.

The limit of one code review phase comes from the implementation, not from the design:

- Spyhop finds the state of the turn by the name `code_review` alone (`phase_runner.py`, `work_runner.py`).
- When the run completes, Spyhop reads the ledger of `/code-review-loop`.

Before `b067088`, an Orca run put the review command in `CLAUDE-TASK.md`. That reason does not apply anymore.

## Decision

Each phase has one of four kinds. The kind sets who acts, whether the phase changes the branch, and what can repeat.

| Kind | What it does | Phases of today |
|---|---|---|
| `agent` | Starts a new agent session with a goal that Spyhop knows | `plan`, `implement` |
| `approval` | A person approves something before the run continues | `plan_review` |
| `command` | A turn of the implementation session runs a command from the configuration | `code_review` |
| `checks` | Checkpoints verify the work and give verdicts | `checks` |

| | `agent` | `approval` | `command` | `checks` |
|---|---|---|---|---|
| Actor | An agent with its model (`plan_model` or `model`) | A person (`spyhop approve`, the Orca board) | The implementation session, which knows why it made each choice | `claude -p --agent checkpoint-<name>`, with no memory |
| Session | New | None | The implementation session, or a new one when it does not exist | One for each checkpoint |
| Changes the branch | `plan`: no. `implement`: yes | No | Yes | No: HEAD stays the same and the worktree stays clean |
| Result | `CLAUDE-PLAN.md`, or commits and `CLAUDE-RESULT.md` | An approval, or changes to the plan | Commits and a new `CLAUDE-RESULT.md` | A verdict with findings and proof (ADR 0006) |
| On failure | The run waits | The run does not continue | The run waits | `on_fail: human` or `on_fail: fix` |

These rules apply to all the kinds:

1. The kind can repeat, the instance cannot. Each agent goal is in the pipeline at most once, and `implement` exactly once. Each approval is for one thing. Command phases can repeat, and each command phase has its own identity for its state. Checks phases can repeat, and each checkpoint is in the pipeline at most once, because Spyhop finds its verdict by its name.
2. A command phase comes after `implement`, because it needs the implementation session.
3. A checks phase comes after each phase that changes the branch: `implement` and each command phase. Thus no change reaches the end of the pipeline without a check.
4. The turns `fix`, `answer` and `message` are not phases. An event starts them, not a position in the pipeline.
5. A check without an agent, for example a script that gives `PASS` or `FAIL` by its exit code, is a kind of checkpoint, not a kind of phase. It uses the stages, the verdict of its inputs (ADR 0007) and `on_fail` of the checks phase.

The configuration names each phase by its kind:

```yaml
- agent: plan
- approval: plan
- agent: implement
- command: /code-review-loop --rounds 2
- command: /pr-check --skip-pr-reviewer covered by code-review-loop
- checks: [format, regressions]
  on_fail: fix
```

The forms of today (`- plan`, `- plan_review`, `- implement`, `- code_review: <command>`) stay as aliases.

## Consequences

- A pipeline can run `/code-review-loop` and `/pr-check` as two command phases.
- `validate_pipeline` does not refuse a second command phase. It refuses a pipeline in which no checks phase comes after a phase that changes the branch. A pipeline that ends with `code_review` becomes invalid.
- The state of a command turn has an identity for each phase. Spyhop reads the ledger only for a command phase that runs `/code-review-loop`.
- `agents.review_command` adds a command phase only when the pipeline has none, as `with_code_review` does today.
- A run keeps the pipeline that it started with, so the aliases keep the runs that started before the change.
- GLOSSARY.md names the four kinds. **Command phase** replaces **Code review phase**. The configuration keys `agent:`, `approval:` and `command:` come with the code.
- The `format` checkpoint can become a check without an agent.

## Rejected alternatives

- `/pr-check` as a checkpoint. After an exclusive checkpoint, HEAD must not change and the worktree must be clean, and `/pr-check` rebases and commits. A checkpoint also runs only with the tools `Bash`, `Read`, `Glob`, `Grep` and `StructuredOutput`, and `/pr-check` needs the `Agent` tool for its subagents.
- Two commands in the text of one code review phase. The model decides if it runs both commands and in which order, and the two commands share one timeout.
- A phase kind for checks without an agent. It would repeat the stages, the verdicts and `on_fail` of the checks phase.
