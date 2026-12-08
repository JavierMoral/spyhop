"""The commands that start, follow and change the runs."""

import asyncio
import csv
import dataclasses
import fcntl
import json
import logging
import os
import re
import statistics
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import typer

from spyhop.application.evals import EVAL_TICKETS_ENV_VAR
from spyhop.application.executions import history as agent_history
from spyhop.application.executions import profile_history, total_tokens
from spyhop.application.janitor import Cleanup, WorktreeRemover
from spyhop.application.plan_chat import chat_lock
from spyhop.application.pull_request_watcher import status_lines
from spyhop.application.stats import checkpoint_stats, escapes, run_stats
from spyhop.application.step_runner import log_file
from spyhop.cli.common import (
    ConfigOption,
    _duration,
    _existing_database,
    _finish,
    _format,
    _jira_client,
    _load,
    _orca,
    _run_commands,
    _setup_logging,
    _wake,
    app,
)
from spyhop.config.paths import (
    archive_dir,
    database_file,
    state_dir,
)
from spyhop.daemon import run_daemon
from spyhop.domain.clock import utc_now
from spyhop.domain.enums import RunStatus, WaitingReason
from spyhop.domain.exceptions import SpyhopError
from spyhop.domain.models import AgentExecution, AutomationRun
from spyhop.infrastructure.agent_state import AGENT_STATES, pane_key, write_state
from spyhop.infrastructure.config_guard import guard as config_guard
from spyhop.infrastructure.fact_gate import GATE_STATES
from spyhop.infrastructure.fact_gate import gate as fact_gate
from spyhop.infrastructure.jira.mapping import ticket_text
from spyhop.infrastructure.persistence.database import connect
from spyhop.infrastructure.persistence.repositories import (
    ExecutionRepository,
    PollerStateRepository,
    PullRequestRepository,
    RunRepository,
    SessionRepository,
    StepRunRepository,
    WorktreeRepository,
)
from spyhop.infrastructure.process.code_watch import CodeWatch
from spyhop.infrastructure.process.units import SystemdUnits


@app.command()
def run(
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Override application.dry_run")
    ] = None,
    once: Annotated[bool, typer.Option(help="Poll once and exit")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    """Run the daemon in the foreground."""

    _setup_logging(verbose)

    settings = _load(config)

    if dry_run is not None:
        settings.application.dry_run = dry_run

    try:
        # The code of the start is the code that this process loaded.

        code = None if once else CodeWatch()
        restart = asyncio.run(run_daemon(settings, once=once, code=code))
    except SpyhopError as error:
        logging.getLogger("spyhop").error("%s", error)

        raise typer.Exit(1) from None

    if restart:
        # The same process, with the new code: systemd sees no stop.

        os.execv(sys.executable, [sys.executable, "-m", "spyhop", *sys.argv[1:]])


@app.command()
def status(
    issue_key: Annotated[str | None, typer.Argument(help="Only this ticket")] = None,
    config: ConfigOption = None,
    show_all: Annotated[bool, typer.Option("--all", help="Include finished runs")] = False,
    timeline: Annotated[
        bool, typer.Option("--timeline", help="Show what happened to each run, in order")
    ] = False,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to read")
    ] = None,
) -> None:
    """Show the last poll and the automation runs."""

    settings = _load(config)
    use_dry_run = settings.application.dry_run if dry_run is None else dry_run
    database = database_file(use_dry_run)

    if not database.exists():
        typer.echo(f"No database yet at {database}; has `spyhop run` been started?")

        return

    connection = connect(database)
    poller_state = PollerStateRepository(connection)
    sessions = SessionRepository(connection)
    steps = StepRunRepository(connection)
    run_repository = RunRepository(connection)
    runs = run_repository.list(issue_key=issue_key, include_terminal=show_all)

    typer.echo(f"Database:       {database}{' (dry run)' if use_dry_run else ''}")
    typer.echo(f"Last good poll: {_format(poller_state.last_success_at())}")
    typer.echo(f"Watermark:      {_format(poller_state.watermark())}")

    last_error = poller_state.last_error()

    if last_error:
        typer.echo(f"Last error:     {last_error}")

    worktree = WorktreeRepository(connection).find_current(issue_key) if issue_key else None

    if worktree is not None:
        for line in status_lines(PullRequestRepository(connection).list(worktree.id)):
            typer.echo(line)

    typer.echo("")

    if not runs:
        typer.echo("No runs." if show_all else "No active runs (use --all to include finished).")

        return

    typer.echo(f"{'RUN':<10}{'TICKET':<14}{'STATUS':<20}{'WORKFLOW':<18}{'ENTERED':<22}TRIGGER")

    for automation_run in runs:
        typer.echo(
            f"{automation_run.id[:8]:<10}{automation_run.issue_key:<14}"
            f"{automation_run.status:<20}{automation_run.workflow_name:<18}"
            f"{_format(automation_run.triggered_at):<22}{automation_run.trigger_status}"
        )

        if automation_run.retry_of:
            typer.echo(f"{'':<24}retry of {automation_run.retry_of[:8]}")

        if automation_run.waiting_reason:
            typer.echo(
                f"{'':<24}waiting: {automation_run.waiting_reason}"
                f"{_wait_age(automation_run, settings.application.old_wait_days)}"
            )

        if automation_run.error_message:
            typer.echo(f"{'':<24}{automation_run.error_message}")

        for session in sessions.list_for_run(automation_run.id):
            typer.echo(
                f"{'':<24}agent: {session.role or '-'} {session.model or '-'} "
                f"{session.agent_handle or '-'} {session.status}"
            )

        for turn in steps.list_work(automation_run.id):
            typer.echo(
                f"{'':<24}turn: {turn.name} {turn.turn} {turn.outcome or 'running'} "
                f"session {turn.session_id} log {log_file(turn)}"
            )

        if timeline:
            for event in run_repository.events(automation_run.id):
                typer.echo(
                    f"{'':<24}{_format(event.at)}  {event.kind}"
                    f"{f': {event.detail}' if event.detail else ''}"
                )


@app.command()
def stats(
    agent: Annotated[
        str | None,
        typer.Argument(help="The agent, for example implement or checkpoint-security"),
    ] = None,
    days: Annotated[int, typer.Option(min=1, help="Only the last days")] = 30,
    by: Annotated[
        Literal["day", "week", "month"], typer.Option(help="The period of each row of an agent")
    ] = "week",
    source: Annotated[
        Literal["pipeline", "eval", "all"],
        typer.Option(help="The executions of the runs, of the evals, or both"),
    ] = "pipeline",
    as_csv: Annotated[
        bool, typer.Option("--csv", help="Print each execution as CSV, for other tools")
    ] = False,
    profile: Annotated[
        bool, typer.Option("--profile", help="Show where the agent can improve")
    ] = False,
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to read")
    ] = None,
) -> None:
    """Show what the runs and the agents of the last days took.

    Without an agent, shows the runs and a summary of each agent. With an
    agent, shows how its tokens and its time change, period by period. The
    service records an execution for each Claude session of a checkpoint, of
    an agent of a run, and of the supervisor session. `spyhop eval` records
    its runs with the source eval. TIME is the time that the agent worked,
    without the waits for a person. IN counts the input tokens with the cache.

    With --profile, shows the medians of the tool calls (CALLS), of the
    growth of the context that each later call pays again (CTX+), of the size
    of the tool results (RESULT), of the Bash calls that start like an earlier
    call (REPEAT), and of the errors. MAX is the largest tool result. TOOLS and
    ERRORS add the calls and the errors of the period: exit (an exit code that
    is not zero), hook (a hook blocked the call), denied (the permissions or
    the person refused the call), and tool (the input of the call is not
    valid).

    Without an agent, also shows the completed runs whose pull requests got
    a review of another person or a CI failure after the run finished, and
    for each checkpoint the runs in which it gave a verdict, the runs in
    which it failed, and the runs that went on with its FAIL because a
    person accepted it."""

    connection = connect(_existing_database(config, dry_run))
    since = utc_now() - timedelta(days=days)
    executions = ExecutionRepository(connection).list(
        agent, since, None if source == "all" else source
    )

    if as_csv:
        writer = csv.writer(sys.stdout)

        writer.writerow(field.name for field in dataclasses.fields(AgentExecution))

        for execution in executions:
            writer.writerow(
                json.dumps(value) if isinstance(value, dict) else value
                for value in (
                    getattr(execution, field.name) for field in dataclasses.fields(execution)
                )
            )

        return

    if agent is None:
        run_repository = RunRepository(connection)
        runs = [
            run for run in run_repository.list(include_terminal=True) if run.created_at >= since
        ]
        result = run_stats(runs, {run.id: run_repository.events(run.id) for run in runs})
        statuses = ", ".join(f"{status} {count}" for status, count in result.runs_by_status.items())

        typer.echo(
            f"Runs of the last {days} days: {len(runs)}{f' ({statuses})' if statuses else ''}"
        )
        typer.echo(f"Median time to the plan: {_duration(result.median_plan_seconds)}")
        typer.echo(f"Median time to complete: {_duration(result.median_completed_seconds)}")
        typer.echo(f"Restarts of agents: {result.restarts}")

        pull_requests = PullRequestRepository(connection)
        escaped = escapes(
            runs,
            {
                run.worktree_id: pull_requests.events(run.worktree_id)
                for run in runs
                if run.worktree_id
            },
        )

        typer.echo(
            f"Completed runs with a review afterwards: {escaped.reviewed} of "
            f"{escaped.completed}; with a CI failure afterwards: {escaped.ci_failed} of "
            f"{escaped.completed}"
        )

        step_runs = StepRunRepository(connection)
        checkpoints = checkpoint_stats(
            runs, {run.id: step_runs.list_for_run(run.id) for run in runs}
        )

        if checkpoints:
            typer.echo(f"\n{'CHECKPOINT':<26}{'RUNS':>6}{'FAILED':>8}{'ACCEPTED':>10}")

        for checkpoint in checkpoints:
            typer.echo(
                f"{checkpoint.name:<26}{checkpoint.runs:>6}{checkpoint.failed:>8}"
                f"{checkpoint.accepted:>10}"
            )

        groups: dict[str, list[AgentExecution]] = {}

        for execution in executions:
            groups.setdefault(execution.agent, []).append(execution)

        if groups:
            typer.echo(
                f"\n{'AGENT':<26}{'RUNS':>6}{'PASS':>6}{'MEDIAN TIME':>13}"
                f"{'MEDIAN TOKENS':>15}  LAST"
            )

        for name, group in sorted(groups.items()):
            verdicts = [execution.outcome for execution in group if execution.outcome]
            passed = (
                f"{sum(verdict == 'PASS' for verdict in verdicts) / len(verdicts):.0%}"
                if verdicts
                else "-"
            )

            typer.echo(
                f"{name:<26}{len(group):>6}{passed:>6}"
                f"{_time(statistics.median(e.active_ms for e in group)):>13}"
                f"{_tokens(statistics.median(total_tokens(e) for e in group)):>15}"
                f"  {_format(group[-1].started_at)}"
            )

        return

    if not executions:
        typer.echo(f"No executions of {agent} in the last {days} days.")

        return

    if profile:
        typer.echo(
            f"{'PERIOD':<12}{'RUNS':>6}{'CALLS':>7}{'CTX+':>8}{'RESULT':>9}{'MAX':>9}"
            f"{'REPEAT':>8}{'ERRORS':>8}  TOOLS / ERRORS"
        )

        for item in profile_history(executions, by):
            tools = " ".join(f"{name} {count}" for name, count in list(item.calls.items())[:4])
            errors = " ".join(f"{kind} {count}" for kind, count in item.errors.items())

            typer.echo(
                f"{item.period:<12}{item.count:>6}{item.median_calls:>7g}"
                f"{_tokens(item.median_context_added_tokens):>8}"
                f"{_tokens(item.median_result_bytes) + 'B':>9}"
                f"{_tokens(item.max_result_bytes) + 'B':>9}"
                f"{item.median_repeated_bash:>8g}{item.median_errors:>8g}"
                f"  {tools}{f' / {errors}' if errors else ''}"
            )

        return

    typer.echo(
        f"{'PERIOD':<12}{'RUNS':>6}{'PASS':>6}{'TIME':>9}{'P90':>9}"
        f"{'IN':>9}{'OUT':>8}{'TOTAL':>9}  NEW VERSION"
    )

    for row in agent_history(executions, by):
        passed = f"{row.passed / row.count:.0%}" if row.passed is not None else "-"

        typer.echo(
            f"{row.period:<12}{row.count:>6}{passed:>6}"
            f"{_time(row.median_active_ms):>9}{_time(row.p90_active_ms):>9}"
            f"{_tokens(row.median_input_tokens):>9}{_tokens(row.median_output_tokens):>8}"
            f"{_tokens(row.total_tokens):>9}  {' '.join(row.new_versions)}"
        )


def _time(milliseconds: float) -> str:
    return (
        f"{milliseconds / 1000:.0f}s" if milliseconds < 60_000 else _duration(milliseconds / 1000)
    )


def _wait_age(automation_run: AutomationRun, old_wait_days: float) -> str:
    """Since when a run waits for a person, and whether the wait is old or
    snoozed."""

    if automation_run.status is not RunStatus.WAITING_FOR_HUMAN or (
        automation_run.status_changed_at is None
    ):
        return ""

    now = utc_now()
    age = now - automation_run.status_changed_at
    days, rest = divmod(age, timedelta(days=1))
    text = f" for {f'{days}d ' if days else ''}{_duration(rest.total_seconds())}"

    if automation_run.snoozed_until is not None and automation_run.snoozed_until > now:
        return f"{text}, snoozed until {_format(automation_run.snoozed_until)}"

    if old_wait_days and age >= timedelta(days=old_wait_days):
        return f"{text}  ⚠ OLD WAIT: decide, or run spyhop snooze {automation_run.issue_key}"

    return text


_SNOOZE_DURATION = re.compile(r"(\d+)([mhd])")


def _until(when: str) -> datetime:
    """The end of a snooze: a duration such as 30m, 4h or 2d, or a local date
    and time such as 2026-12-10 or "2026-12-10 09:00"."""

    duration = _SNOOZE_DURATION.fullmatch(when.strip())

    if duration:
        unit = {"m": "minutes", "h": "hours", "d": "days"}[duration[2]]

        return utc_now() + timedelta(**{unit: int(duration[1])})

    try:
        until = datetime.fromisoformat(when.strip())
    except ValueError:
        raise typer.BadParameter("use 30m, 4h, 2d, 2026-12-10 or '2026-12-10 09:00'") from None

    return until.astimezone() if until.tzinfo is None else until


def _tokens(count: float) -> str:
    for limit, unit in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if count >= limit:
            return f"{count / limit:.1f}{unit}"

    return str(round(count))


@app.command()
def fail(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose active run is given up")],
    reason: Annotated[str, typer.Option(help="Recorded as the run's error")] = (
        "marked as failed by a person"
    ),
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Mark a ticket's active run as FAILED, freeing its agent slot.

    For runs Spyhop cannot conclude by itself, such as one waiting with
    unknown_state. The daemon stops the turn or the checkpoints that run.
    The worktree in Orca is left untouched."""

    _finish(lambda: _run_commands(config, dry_run).fail(issue_key, reason))


@app.command()
def snooze(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose wait is snoozed")],
    when: Annotated[
        str, typer.Argument(help="For how long (30m, 4h, 2d), or until when (2026-12-10)")
    ],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Decide later: snooze the wait of a run that waits for a person.

    `spyhop status` does not mark the wait as old until then. Then the
    supervisor session gets a reminder. A new wait of the run ends the
    snooze."""

    until = _until(when)

    _finish(lambda: _run_commands(config, dry_run).snooze(issue_key, until))


@app.command()
def retry(
    target: Annotated[str, typer.Argument(help="Run id (or its first characters) or ticket key")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Start a finished run again as a new run on the same worktree.

    With a ticket key, retries the ticket's latest run. The running daemon
    picks the new run up on its next cycle."""

    _finish(lambda: _run_commands(config, dry_run).retry(target))


@app.command()
def cleanup(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose worktree is removed")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Remove a ticket's worktree now, whatever its JIRA status.

    Cancels the ticket's active run and stops its agents. Removal is never
    forced: with uncommitted changes the worktree stays, marked
    CLEANUP_BLOCKED, until they are committed or discarded. Orca keeps the
    branch unless it is merged."""

    settings = _load(config)
    connection = connect(_existing_database(config, dry_run, settings))
    worktrees = WorktreeRepository(connection)
    worktree = worktrees.find_current(issue_key.upper())

    if worktree is None:
        typer.echo(f"{issue_key.upper()} has no worktree to remove.", err=True)

        raise typer.Exit(1)

    try:
        orca = _orca(settings)
        remover = WorktreeRemover(
            RunRepository(connection),
            worktrees,
            worktree_host=orca,
            terminal_host=orca,
            board=orca,
            units=SystemdUnits(),
            repositories=settings.repositories,
            archive_dir=archive_dir(),
        )

        async def remove() -> Cleanup:
            await remover.ensure_ready()

            return await remover.clean_up(worktree, "cleaned up by a person")

        outcome = asyncio.run(remove())
    except SpyhopError as error:
        typer.echo(f"{worktree.issue_key}: removal not finished: {error}", err=True)

        raise typer.Exit(1) from None
    finally:
        # The run can be cancelled also when the worktree stays.

        _wake()

    if outcome is Cleanup.BLOCKED:
        blocked = worktrees.get(worktree.id)

        typer.echo(
            f"{worktree.issue_key}: {worktree.path} not removed: "
            f"{blocked.cleanup_error if blocked else 'refused by Orca'}",
            err=True,
        )

        raise typer.Exit(1)

    typer.echo(f"{worktree.issue_key}: {worktree.path} removed")


@app.command()
def approve(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose plan is approved")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Approve the plan of a run that waits for its review.

    The running daemon starts the next phase on its next cycle. The card of
    the worktree also moves to orca.plan_approved_status, to show it on the
    board."""

    _finish(lambda: _run_commands(config, dry_run).approve(issue_key))


@app.command()
def replan(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose plan changes")],
    changes: Annotated[str, typer.Argument(help="The changes to the plan")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Give the plan session the changes to CLAUDE-PLAN.md.

    For a plan that waits for its review. The running daemon starts the turn
    on its next cycle, and the plan waits for the review again."""

    _finish(lambda: _run_commands(config, dry_run).replan(issue_key, changes))


@app.command("plan-chat")
def plan_chat(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose plan session opens")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Talk with the plan session in an interactive Claude.

    For a plan that waits for its review. Claude resumes the session that
    wrote CLAUDE-PLAN.md, in the worktree. While Claude runs, the daemon
    does not follow the run. After you exit, the plan waits for the review
    again: use approve or replan."""

    connection = connect(_existing_database(config, dry_run))
    runs = RunRepository(connection)
    steps = StepRunRepository(connection)
    active = runs.list(issue_key=issue_key.upper())

    if not active or active[0].waiting_reason is not WaitingReason.PLAN_REVIEW:
        typer.echo(f"{issue_key.upper()} has no plan that waits for a review.", err=True)

        raise typer.Exit(1)

    [automation_run, *_] = active
    worktree = (
        WorktreeRepository(connection).get(automation_run.worktree_id)
        if automation_run.worktree_id
        else None
    )
    session = steps.last_session(automation_run.id, "plan")

    if worktree is None or not worktree.path.exists() or session is None:
        typer.echo(
            f"{automation_run.issue_key}: the plan session or its worktree is gone.", err=True
        )

        raise typer.Exit(1)

    lock_file = chat_lock(state_dir() / "checkpoints", automation_run.id)

    lock_file.parent.mkdir(parents=True, exist_ok=True)

    with lock_file.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            typer.echo(f"{automation_run.issue_key}: a plan chat already runs.", err=True)

            raise typer.Exit(1) from None

        # With the lock, the daemon starts no turn. Read the run again: a
        # turn that started before the lock must end first.

        current = runs.get(automation_run.id)
        last = steps.last_work(automation_run.id)

        if (
            current is None
            or current.waiting_reason is not WaitingReason.PLAN_REVIEW
            or current.plan_changes is not None
            or runs.pending_messages(automation_run.id)
            or last is None
            or last.status != "DONE"
        ):
            typer.echo(
                f"{automation_run.issue_key}: a turn of the plan session runs or waits to start. "
                "Try again after it.",
                err=True,
            )

            raise typer.Exit(1)

        typer.echo(f"{automation_run.issue_key}: plan session {session} in {worktree.path}")

        try:
            subprocess.run(["claude", "--resume", session], cwd=worktree.path, check=False)
        except OSError as error:
            typer.echo(f"Cannot run claude: {error}", err=True)

            raise typer.Exit(1) from None

    _wake()
    typer.echo(f"{automation_run.issue_key}: the plan waits for its review. Use approve or replan.")


@app.command()
def tell(
    issue_key: Annotated[str, typer.Argument(help="Ticket whose agent gets the message")],
    text: Annotated[str, typer.Argument(help="The message for the agent")],
    config: ConfigOption = None,
    dry_run: Annotated[
        bool | None, typer.Option("--dry-run/--no-dry-run", help="Which database to use")
    ] = None,
) -> None:
    """Send a message to the agent of a ticket's active run.

    The agent gets it as its next turn: at once when the run waits, or when
    the turn that runs ends. After a completed run, a new run starts where
    the implementation session makes the change, and the checkpoints after
    the implementation run again."""

    settings = _load(config)
    connection = connect(_existing_database(config, dry_run, settings))
    active = RunRepository(connection).list(issue_key=issue_key.upper())

    if not active:
        _finish(lambda: _run_commands(config, dry_run).change(issue_key, text))

        return

    if StepRunRepository(connection).last_work(active[0].id) is None:
        typer.echo(f"{active[0].issue_key}: the agent of the run has not started yet.", err=True)

        raise typer.Exit(1)

    _finish(lambda: _run_commands(config, dry_run).message(issue_key, text))


@app.command()
def ticket(
    issue_key: Annotated[str, typer.Argument(help="Ticket to read")],
    config: ConfigOption = None,
) -> None:
    """Show a JIRA ticket with all its fields and comments.

    Rich text becomes plain text. Fields without a value are left out. When
    SPYHOP_EVAL_TICKETS is set, `spyhop eval` runs: the ticket comes from
    the <KEY>.txt file in that directory, not from JIRA."""

    eval_tickets = os.environ.get(EVAL_TICKETS_ENV_VAR)

    if eval_tickets:
        ticket_file = Path(eval_tickets) / f"{issue_key.upper()}.txt"

        if not ticket_file.is_file():
            typer.echo(f"{issue_key.upper()}: the eval has no ticket {ticket_file}", err=True)

            raise typer.Exit(1)

        typer.echo(ticket_file.read_text(), nl=False)

        return

    settings = _load(config)

    async def read() -> dict[str, Any]:
        async with _jira_client(settings) as jira:
            return await jira.issue(issue_key.upper(), ["*all"], expand="names")

    try:
        issue = asyncio.run(read())
    except SpyhopError as error:
        typer.echo(f"{issue_key.upper()}: cannot read the ticket: {error}", err=True)

        raise typer.Exit(1) from None

    typer.echo(ticket_text(issue), nl=False)


@app.command(hidden=True)
def hook() -> None:
    """Record the state of the Claude agent of this terminal. The Claude Code
    hooks of each worktree run this command with the event on stdin."""

    # A hook must never stop Claude: any problem here is ignored.

    try:
        pane = pane_key(dict(os.environ))

        if pane is not None and write_state(
            state_dir() / AGENT_STATES, pane, json.loads(sys.stdin.read() or "{}")
        ):
            _wake()
    except Exception as error:  # noqa: BLE001
        logging.getLogger("spyhop").debug("hook ignored: %s", error)


@app.command(hidden=True)
def gate() -> None:
    """Refuse the first change of each existing file in a Claude session,
    with the facts to give first (agents.fact_gate). The PreToolUse hook of
    each worktree runs this command with the event on stdin."""

    # A hook must never stop Claude: any problem here lets the call go through.

    try:
        reason = fact_gate(state_dir() / GATE_STATES, json.loads(sys.stdin.read() or "{}"))
    except Exception as error:  # noqa: BLE001
        logging.getLogger("spyhop").debug("gate ignored: %s", error)

        return

    _deny(reason)


@app.command(hidden=True)
def guard() -> None:
    """Refuse each change of a file that configures the checks of the code.
    The PreToolUse hook of each worktree runs this command with the event on
    stdin."""

    # A hook must never stop Claude: any problem here lets the call go through.

    try:
        reason = config_guard(json.loads(sys.stdin.read() or "{}"))
    except Exception as error:  # noqa: BLE001
        logging.getLogger("spyhop").debug("guard ignored: %s", error)

        return

    _deny(reason)


def _deny(reason: str | None) -> None:
    """Writes the answer of a PreToolUse hook that refuses the call for
    ``reason``. Writes nothing for None, which lets the call go through."""

    if reason is not None:
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }

        typer.echo(json.dumps({"hookSpecificOutput": decision}))
