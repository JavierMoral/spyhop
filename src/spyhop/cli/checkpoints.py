"""The `spyhop checkpoints` commands."""

import json
from pathlib import Path
from typing import Annotated

import typer

from spyhop.application.checkpoint_planner import AGENT_PREFIX, CheckpointPlanner
from spyhop.application.checkpoint_verdicts import (
    VERDICTS_FILE,
    check_verdicts,
    fingerprint,
    run_reason,
)
from spyhop.application.run_commands import when_it_acts
from spyhop.application.workflow_resolver import WorkflowResolver
from spyhop.cli.common import (
    ConfigOption,
    _existing_database,
    _finish,
    _input_values,
    _load,
    _run_commands,
    _wake,
    _workflow,
    checkpoints_app,
)
from spyhop.cli.steps import steps_exec
from spyhop.config.paths import (
    claude_agents_dir,
)
from spyhop.config.settings import Settings
from spyhop.domain.exceptions import SpyhopError
from spyhop.domain.models import AutomationRun, ChecksPhase, ResolvedWorkflow
from spyhop.infrastructure.persistence.database import connect
from spyhop.infrastructure.persistence.repositories import (
    RunRepository,
)


@checkpoints_app.command("plan")
def checkpoints_plan(
    workflow: Annotated[
        str | None,
        typer.Option(help="Workflow name, instead of the run of the current worktree"),
    ] = None,
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to read")
    ] = None,
) -> None:
    """Print as JSON the checks phases of the pipeline and their stages.

    Without --workflow, the workflow is the one of the run whose worktree holds
    the current directory. A stage holds read checkpoints that run in
    parallel, or one exclusive checkpoint. Each checkpoint has the current
    fingerprint of its inputs, or null when it reads the ticket and there is
    no run."""

    settings = _load(config)

    try:
        resolved, root, issue_key = _workflow(settings, workflow, config, dry_run)
        planner = CheckpointPlanner(claude_agents_dir())
        phases = [
            (index, phase, planner.plan(phase.checkpoints))
            for index, phase in enumerate(resolved.phases)
            if isinstance(phase, ChecksPhase)
        ]
        inputs = {name: planner.read(name).inputs for name in resolved.checkpoints}
        wanted = {"base", "head"}.union(*inputs.values())

        if issue_key is None:
            wanted.discard("ticket")

        values = _input_values(settings, resolved, root, issue_key, wanted) if phases else {}
    except SpyhopError as error:
        typer.echo(str(error), err=True)

        raise typer.Exit(1) from None

    def checkpoint_inputs(name: str) -> str | None:
        if not set(inputs[name]) <= values.keys():
            return None

        return fingerprint({key: values[key] for key in inputs[name]})

    plan = {
        "workflow": resolved.name,
        "base_branch": resolved.base_branch,
        "base": values.get("base"),
        "head": values.get("head"),
        "phases": [
            {
                "phase": index,
                "on_fail": phase.on_fail,
                "rounds": phase.rounds,
                "stages": [
                    {
                        "mode": stage.mode,
                        "checkpoints": [
                            {
                                "name": name,
                                "agent": f"{AGENT_PREFIX}{name}",
                                "inputs": checkpoint_inputs(name),
                            }
                            for name in stage.checkpoints
                        ],
                    }
                    for stage in stages
                ],
            }
            for index, phase, stages in phases
        ],
    }

    typer.echo(json.dumps(plan, indent=2))


@checkpoints_app.command("accept")
def checkpoints_accept(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose failed checkpoints you accept")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Accept the failed checkpoints of a run that waits for you.

    The run goes on to the next phase on the next cycle, as if the
    checkpoints passed. The verdicts and the reports do not change."""

    _finish(lambda: _run_commands(config, dry_run).accept(issue_key))


@checkpoints_app.command("rerun")
def checkpoints_rerun(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose checkpoints run again")],
    failed: Annotated[
        bool, typer.Option("--failed", help="Run only the failed and stale checkpoints")
    ] = False,
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Run the checkpoints of the current phase again.

    For a run that waits with checkpoints_failed when the inputs did not
    change: for example, after you repaired the bundle of the worktree. The
    running daemon starts the new round on its next cycle, or when an agent
    slot is free. With --failed, the round keeps each PASS whose inputs did
    not change."""

    settings, runs, automation_run, resolved = _active_run(config, dry_run, issue_key)

    if (
        resolved is None
        or automation_run.phase >= len(resolved.phases)
        or not isinstance(resolved.phases[automation_run.phase], ChecksPhase)
    ):
        typer.echo(f"{automation_run.issue_key} does not run checkpoints now.", err=True)

        raise typer.Exit(1)
    runs.request_checks(automation_run.id, failed)
    _wake()

    when = when_it_acts(runs, automation_run, settings.application.max_concurrent_agents)

    typer.echo(f"{automation_run.issue_key}: the checkpoints run again {when}.")


@checkpoints_app.command("skip")
def checkpoints_skip(
    issue_key: Annotated[str, typer.Argument(help="Ticket of the run")],
    name: Annotated[str, typer.Argument(help="The checkpoint to skip")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Skip a checkpoint for the rest of the run.

    The checkpoint does not run in the next rounds of the run, and its FAIL
    does not count. A run that waits with checkpoints_failed only for this
    checkpoint goes on to the next phase on the next cycle."""

    settings, runs, automation_run, resolved = _active_run(config, dry_run, issue_key)
    names = {
        checkpoint
        for phase in (resolved.phases[automation_run.phase :] if resolved else ())
        if isinstance(phase, ChecksPhase)
        for checkpoint in phase.checkpoints
    }

    if name not in names:
        typer.echo(
            f"{automation_run.issue_key} runs no checkpoint {name} in this phase or later.",
            err=True,
        )

        raise typer.Exit(1)

    runs.skip_checkpoint(automation_run.id, name)
    _wake()

    when = when_it_acts(runs, automation_run, settings.application.max_concurrent_agents)

    typer.echo(f"{automation_run.issue_key}: {name} is skipped for the rest of the run {when}.")


def _skips(
    config: Path | None, dry_run: bool | None, settings: Settings, issue_key: str | None
) -> frozenset[str]:
    """The checkpoints that a person skipped for the active run of the
    ticket. Empty without a ticket or an active run."""

    if issue_key is None:
        return frozenset()

    runs = RunRepository(connect(_existing_database(config, dry_run, settings)))
    active = runs.list(issue_key=issue_key)

    return runs.skipped_checkpoints(active[0].id) if active else frozenset()


def _active_run(
    config: Path | None, dry_run: bool | None, issue_key: str
) -> tuple[Settings, RunRepository, AutomationRun, ResolvedWorkflow | None]:
    """The settings, the runs, the active run of the ticket and its workflow.
    Exits with 1 when the ticket has no active run."""

    settings = _load(config)
    runs = RunRepository(connect(_existing_database(config, dry_run, settings)))
    active = runs.list(issue_key=issue_key.upper())

    if not active:
        typer.echo(f"{issue_key.upper()} has no active run.", err=True)

        raise typer.Exit(1)

    return settings, runs, active[0], WorkflowResolver(settings).resolve_for_run(active[0])


@checkpoints_app.command("exec", hidden=True)
def checkpoints_exec(
    name: Annotated[str, typer.Argument(help="The checkpoint")],
    base: Annotated[str, typer.Option(help="The SHA where the branch starts")],
    head_sha: Annotated[str, typer.Option("--head", help="The SHA to check")],
    root: Annotated[Path, typer.Option(help="The root of the worktree")],
    output: Annotated[Path, typer.Option(help="The file for the result")],
) -> None:
    """The old name of `spyhop steps exec`, for the units that started before
    it."""

    steps_exec(name, root, output, base, head_sha)


@checkpoints_app.command("check")
def checkpoints_check(
    workflow: Annotated[
        str | None,
        typer.Option(help="Workflow name, instead of the run of the current worktree"),
    ] = None,
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to read")
    ] = None,
) -> None:
    """Print as JSON whether all the checkpoints pass on their current inputs.

    Reads CLAUDE-CHECKPOINTS.md at the root of the worktree. Exits with 1 when
    a verdict is missing, is FAIL, or is for older inputs. A checkpoint that
    a person skipped for the run does not count."""

    settings = _load(config)

    try:
        resolved, root, issue_key = _workflow(settings, workflow, config, dry_run)
        planner = CheckpointPlanner(claude_agents_dir())
        skips = _skips(config, dry_run, settings, issue_key)
        inputs = {
            name: planner.read(name).inputs
            for name in dict.fromkeys(resolved.checkpoints)
            if name not in skips
        }
        values = _input_values(
            settings, resolved, root, issue_key, {"head"}.union(*inputs.values())
        )
    except SpyhopError as error:
        typer.echo(str(error), err=True)

        raise typer.Exit(1) from None

    verdicts_file = root / VERDICTS_FILE
    problems = check_verdicts(
        verdicts_file.read_text() if verdicts_file.is_file() else None,
        {name: fingerprint({key: values[key] for key in keys}) for name, keys in inputs.items()},
    )
    reason = run_reason(problems)
    outcome = {
        "workflow": resolved.name,
        "head": values["head"],
        "accepted": reason is None,
        "reason": reason,
        "problems": [
            {"checkpoint": problem.checkpoint, "reason": problem.reason, "detail": problem.detail}
            for problem in problems
        ],
    }

    typer.echo(json.dumps(outcome, indent=2))

    if reason is not None:
        raise typer.Exit(1)
