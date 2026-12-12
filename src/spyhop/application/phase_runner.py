"""Starts the phases of a run's pipeline and acts on their results: the
turns of the headless agents (plan, implement and the command phases), the
checks phases and their fixes, and the end of the run.

An agent works in turns of `claude -p` (see WorkRunner). A turn ends with a
result: done, a question for a person, or nothing valid. The messages of a
person go to the agent as its next turn."""

import logging
from datetime import datetime, timedelta

from spyhop.application.checkpoint_runner import CheckRunner
from spyhop.application.checkpoint_verdicts import VERDICTS_FILE
from spyhop.application.context_builder import (
    PLAN_FILE,
    RESULT_FILE,
    ContextBuilder,
    oneline,
)
from spyhop.application.knowledge import KnowledgeWriter
from spyhop.application.review_ledger import ledger_file, open_findings
from spyhop.application.run_alerts import RunAlerts
from spyhop.application.step_runner import log_file
from spyhop.application.turn_progress import read_progress, repeated_call
from spyhop.application.work_results import stream_file
from spyhop.application.work_runner import IMPLEMENTATION, TurnState, WorkRunner
from spyhop.config.settings import AgentSettings
from spyhop.domain.clock import Clock, utc_now
from spyhop.domain.enums import RunStatus, WaitingReason
from spyhop.domain.exceptions import (
    JiraRateLimitedError,
    JiraUnavailableError,
    OrcaUnavailableError,
    OrcaUncertainError,
    SpyhopError,
)
from spyhop.domain.models import (
    AutomationRun,
    ChecksPhase,
    CommandPhase,
    ResolvedWorkflow,
    StepRun,
    Worktree,
)
from spyhop.domain.protocols import BoardMirror
from spyhop.infrastructure.persistence.repositories import RunRepository

_log = logging.getLogger(__name__)


class PhaseRunner:
    def __init__(
        self,
        runs: RunRepository,
        context: ContextBuilder,
        agents: AgentSettings,
        alerts: RunAlerts,
        work_runner: WorkRunner,
        check_runner: CheckRunner | None = None,
        knowledge: KnowledgeWriter | None = None,
        board: BoardMirror | None = None,
        plan_review_status: str | None = None,
        now: Clock = utc_now,
    ) -> None:
        self._runs = runs
        self._now = now
        # The time and the log offset of the last progress message of each
        # turn. A restart of Spyhop starts again from the start of the turn.
        self._progress: dict[str, tuple[datetime, int]] = {}
        # The size of the log of each turn that runs, and since when it has
        # that size.
        self._log_sizes: dict[str, tuple[int, datetime]] = {}
        self._board = board
        self._plan_review_status = plan_review_status
        self._context = context
        self._agents = agents
        self._alerts = alerts
        self._work = work_runner
        self._check_runner = check_runner
        self._knowledge = knowledge

    async def change_plan(self, run: AutomationRun, worktree: Worktree) -> None:
        """Gives the plan session the changes that a person asked for with
        `spyhop replan`, while the plan waits for its review."""

        changes = self._runs.take_plan_changes(run.id) or ""

        if run.waiting_reason is not WaitingReason.PLAN_REVIEW:
            _log.warning("%s: plan changes ignored: no plan waits for a review", run.issue_key)

            return

        session_id = self._work.last_session(run.id, "plan")

        await self.start_turn(
            run,
            worktree,
            "plan",
            "replan",
            self._context.turn_prompt(
                run.issue_key,
                "replan",
                worktree.path,
                changes=changes,
                new_session=session_id is None,
                minutes=self._work.limit_minutes("plan"),
            ),
            session_id,
        )

    async def enter(
        self, run: AutomationRun, worktree: Worktree, workflow: ResolvedWorkflow, index: int
    ) -> None:
        """Starts the phase at ``index``, or completes the run after the last
        phase."""

        if index >= len(workflow.phases):
            self._runs.mark_completed(run.id)

            _log.info("%s: completed; CLAUDE-RESULT.md is in %s", run.issue_key, worktree.path)

            if self._knowledge is not None:
                await self._knowledge.record(run)

            text = f"run completada; el resultado está en {RESULT_FILE}"

            findings = open_findings(worktree)

            if findings:
                text += (
                    f"; ATENCIÓN: el code review deja {len(findings)} hallazgos abiertos en "
                    f"{ledger_file(worktree)}: "
                    + "; ".join(
                        f"{finding.id} {finding.decision}: {oneline(finding.finding)}"
                        for finding in findings
                    )
                )

            await self._alerts.tell(run, text)

            return

        if index != run.phase:
            self._runs.set_phase(run.id, index)

            run = self._runs.get(run.id) or run

        phase = workflow.phases[index]

        if isinstance(phase, ChecksPhase):
            await self.checks(run, worktree, workflow)
        elif isinstance(phase, CommandPhase):
            # A turn of the implementation session, which knows why it made
            # each choice.

            session_id = self._work.last_session(run.id, *IMPLEMENTATION)

            await self.start_turn(
                run,
                worktree,
                "code_review",
                "code_review",
                self._context.turn_prompt(
                    run.issue_key,
                    "code_review",
                    worktree.path,
                    command=phase.command,
                    new_session=session_id is None,
                    minutes=self._work.limit_minutes("code_review"),
                ),
                session_id,
            )
        elif phase == "plan":
            await self.start_turn(
                run,
                worktree,
                "plan",
                "launch",
                self._context.turn_prompt(
                    run.issue_key, "plan", worktree.path, minutes=self._work.limit_minutes("plan")
                ),
            )
        elif phase == "implement":
            # A new session implements the plan that a person approved. In a
            # workflow without plan_review, it also writes the plan.

            approved = workflow.plan_review or run.waiting_reason is WaitingReason.PLAN_REVIEW

            await self.start_turn(
                run,
                worktree,
                "implement",
                "launch",
                self._context.turn_prompt(
                    run.issue_key,
                    "implement" if approved else "full",
                    worktree.path,
                    minutes=self._work.limit_minutes("implement"),
                ),
            )

    async def start_turn(
        self,
        run: AutomationRun,
        worktree: Worktree,
        name: str,
        turn: str,
        prompt: str,
        session_id: str | None = None,
    ) -> None:
        """Starts a turn of the agent ``name`` in the current phase."""

        row = await self._work.turn(run, worktree, name, turn, prompt, session_id)

        self._runs.mark_resumed(run.id)

        _log.info("%s: turn %s of %s started (%s)", run.issue_key, turn, name, row.session_id)

        await self._alerts.tell(run, f"{self._turn_label(row)} arrancado; log en {log_file(row)}")

    async def work(
        self, run: AutomationRun, worktree: Worktree, workflow: ResolvedWorkflow
    ) -> None:
        """Follows the turn of the current phase and acts on its outcome."""

        state = await self._work.advance(run, worktree)
        phase = workflow.phases[run.phase]
        name = (
            "code_review"
            if isinstance(phase, CommandPhase)
            else "plan"
            if phase == "plan"
            else "implement"
        )
        messages = self._runs.pending_messages(run.id)

        if messages and state.state not in ("running", "blocked"):
            # The messages of a person go before what the end of the turn
            # starts.

            await self._deliver(run, worktree, name, state, messages)

            return

        if state.state == "done" and isinstance(phase, ChecksPhase):
            # A fix or a message for the failed round: the failed and stale
            # checkpoints run again.

            assert state.row is not None and state.row.finished_at is not None

            if run.checks_requested_at is None or run.checks_requested_at < state.row.finished_at:
                self._runs.request_checks(run.id, failed_only=True)

            await self.checks(self._runs.get(run.id) or run, worktree, workflow)

            return

        if state.state == "done" and phase == "plan":
            await self._plan_done(run, worktree, workflow)

            return

        if state.state == "running":
            stall = self._stall(state.row) if state.row is not None else None

            if stall is not None:
                await self._alerts.wait(run, WaitingReason.AGENT_STALLED, stall)

                return

            await self._alerts.resume(run)

            if state.row is not None:
                await self._tell_progress(run, state.row)
        elif state.state == "blocked":
            await self._alerts.wait(run, WaitingReason.UNKNOWN_STATE, state.detail or "")
        elif state.state == "done":
            await self.enter(run, worktree, workflow, run.phase + 1)
        elif state.state == "question":
            await self._alerts.wait(run, WaitingReason.AGENT_QUESTION, state.detail or "")
        elif state.state == "unrun_tests":
            # The same session corrects the test commands of its result: this
            # does not count as a restart.

            assert state.row is not None

            await self.start_turn(
                run,
                worktree,
                name,
                "tests",
                self._context.turn_prompt(
                    run.issue_key,
                    "tests",
                    worktree.path,
                    changes=state.detail or "",
                    stream=stream_file(state.row.output_file),
                    planning=name == "plan",
                    minutes=self._work.limit_minutes(name),
                ),
                state.row.session_id,
            )
        elif state.state == "none":
            await self._alerts.wait(
                run, WaitingReason.UNKNOWN_STATE, f"no turn of {name} in this phase"
            )
        elif run.restarts < self._agents.max_restarts and (
            run.status is RunStatus.RUNNING or run.waiting_reason is WaitingReason.AGENT_STALLED
        ):
            # lost, unfinished or resume_failed: one more turn, in the same
            # session when it still exists. A person can stop a stalled turn
            # to get this turn.

            assert state.row is not None

            self._runs.count_restart(run.id)

            new_session = state.state == "resume_failed"

            await self.start_turn(
                run,
                worktree,
                name,
                "continue",
                self._context.turn_prompt(
                    run.issue_key,
                    "continue",
                    worktree.path,
                    changes=state.detail or state.state,
                    new_session=new_session,
                    planning=name == "plan",
                    minutes=self._work.limit_minutes(name),
                ),
                None if new_session else state.row.session_id,
            )
        else:
            await self._alerts.wait(
                run,
                WaitingReason.UNKNOWN_STATE,
                f"the turn of {name} ended {state.state}: {state.detail}",
            )

    async def checks(
        self, run: AutomationRun, worktree: Worktree, workflow: ResolvedWorkflow
    ) -> None:
        if self._check_runner is None:
            await self._alerts.wait(run, WaitingReason.UNKNOWN_STATE, "checkpoints cannot run here")

            return

        try:
            outcome = await self._check_runner.advance(
                run, worktree, workflow, skips=self._runs.skipped_checkpoints(run.id)
            )
        except (OrcaUnavailableError, OrcaUncertainError):
            raise
        except (JiraUnavailableError, JiraRateLimitedError) as error:
            # The next cycle tries again: a person can do nothing about it.

            _log.warning("%s: checkpoints will run next cycle: %s", run.issue_key, error)

            return
        except SpyhopError as error:
            await self._alerts.wait(
                run, WaitingReason.UNKNOWN_STATE, f"checkpoints cannot run: {error}"
            )

            return

        phase = workflow.phases[run.phase]

        assert isinstance(phase, ChecksPhase)

        if outcome.state == "running":
            await self._alerts.resume(run)
        elif outcome.state == "blocked":
            await self._alerts.wait(run, WaitingReason.UNKNOWN_STATE, outcome.message)
        elif outcome.state == "passed":
            await self.enter(run, worktree, workflow, run.phase + 1)
        elif phase.on_fail == "fix" and outcome.round < phase.rounds and not outcome.stalled:
            await self.request_fix(run, worktree, outcome.failed)
        elif self._runs.take_acceptance(run.id):
            _log.info("%s: a person accepted the failed checkpoints", run.issue_key)

            await self._alerts.tell(
                run, "la persona acepta los checkpoints fallidos; empieza la fase siguiente"
            )
            await self.enter(run, worktree, workflow, run.phase + 1)
        else:
            rounds = f" after {outcome.round} rounds" if phase.on_fail == "fix" else ""

            await self._alerts.wait(
                run,
                WaitingReason.CHECKPOINTS_FAILED,
                f"checkpoints {outcome.message}{rounds}; see {worktree.path / VERDICTS_FILE}",
            )

    async def request_fix(
        self, run: AutomationRun, worktree: Worktree, failed: tuple[str, ...]
    ) -> None:
        """A turn of the implementation session, in the checks phase, fixes
        the findings."""

        session_id = self._work.last_session(run.id, *IMPLEMENTATION)

        await self.start_turn(
            run,
            worktree,
            "implement",
            "fix",
            self._context.turn_prompt(
                run.issue_key,
                "fix",
                worktree.path,
                new_session=session_id is None,
                failed=failed,
                minutes=self._work.limit_minutes("implement"),
            ),
            session_id,
        )

    async def _move_card(self, run: AutomationRun, worktree: Worktree) -> None:
        """Shows on the Orca board that the plan waits for its review. The card
        is only a reflection: an error is a warning."""

        if self._board is None or self._plan_review_status is None:
            return

        try:
            await self._board.set_card_status(worktree.orca_worktree_id, self._plan_review_status)
        except SpyhopError as error:
            _log.warning("%s: the card did not move: %s", run.issue_key, error)

    def _stall(self, row: StepRun) -> str | None:
        """Why the turn that runs looks stalled, or None: its log did not
        change for agents.stall_minutes, or its last agents.loop_calls tool
        calls are the same call."""

        log = log_file(row)
        loop_calls = self._agents.loop_calls

        if loop_calls:
            count, call = repeated_call(log)

            if count >= loop_calls:
                return (
                    f"the agent made the same call {count} times in a row: {call}; "
                    f"log {log}, unit {row.unit}"
                )

        if not self._agents.stall_minutes:
            return None

        try:
            size = log.stat().st_size
        except OSError:
            size = 0

        now = self._now()
        last_size, since = self._log_sizes.get(row.id, (-1, now))

        if size != last_size:
            self._log_sizes[row.id] = (size, now)

            return None

        minutes = (now - since).total_seconds() / 60

        if minutes < self._agents.stall_minutes:
            return None

        return (
            f"the log of the turn did not change for {int(minutes)} min; log {log}, unit {row.unit}"
        )

    async def _tell_progress(self, run: AutomationRun, row: StepRun) -> None:
        """Tells the supervisor session what a long turn did since the last
        message, every agents.progress_minutes."""

        interval = timedelta(minutes=self._agents.progress_minutes)

        if not interval or row.unit is None:
            return

        last, offset = self._progress.get(row.id, (row.started_at, 0))
        now = self._now()

        if now - last < interval:
            return

        progress = read_progress(log_file(row), offset)

        self._progress[row.id] = (now, progress.offset)

        minutes = int((now - row.started_at).total_seconds() // 60)
        text = f"{self._turn_label(row)} en marcha desde hace {minutes} min: "

        if progress.calls:
            text += (
                f"{progress.calls} llamadas desde el último aviso; la última: {progress.last_call}"
            )
        else:
            text += "ninguna llamada nueva desde el último aviso"

        if progress.last_text:
            text += f"; el agente dice: «{progress.last_text}»"

        await self._alerts.tell(run, text)

    def _turn_label(self, row: StepRun) -> str:
        """The turn for the supervisor session, with the round of checkpoints
        that a fix turn fixes."""

        label = f"turno {row.turn} de {row.name}"

        if row.turn == "fix":
            label += f", tras la ronda {self._work.last_round(row.run_id, row.phase)}"

        return label

    def has_messages(self, run: AutomationRun) -> bool:
        return bool(self._runs.pending_messages(run.id))

    def in_plan_chat(self, run: AutomationRun) -> bool:
        return self._work.in_plan_chat(run.id)

    def turn_after_checks(self, run: AutomationRun) -> bool:
        """Whether a turn for the failed round of the current checks phase
        runs or has to be acted on (see WorkRunner)."""

        return self._work.turn_after_checks(run)

    async def _deliver(
        self,
        run: AutomationRun,
        worktree: Worktree,
        name: str,
        state: TurnState,
        messages: list[tuple[int, str]],
    ) -> None:
        session_id = (
            None
            if state.state == "resume_failed"
            else state.row.session_id
            if state.row is not None
            else self._work.last_session(
                run.id, *(IMPLEMENTATION if name in IMPLEMENTATION else (name,))
            )
        )
        turn = "answer" if run.waiting_reason is WaitingReason.AGENT_QUESTION else "message"

        await self.start_turn(
            run,
            worktree,
            name,
            turn,
            self._context.turn_prompt(
                run.issue_key,
                turn,
                worktree.path,
                changes="\n".join(text for _, text in messages),
                new_session=session_id is None,
                planning=name == "plan",
                minutes=self._work.limit_minutes(name),
            ),
            session_id,
        )

        for command_id, _ in messages:
            self._runs.consume_command(command_id)

    async def _plan_done(
        self, run: AutomationRun, worktree: Worktree, workflow: ResolvedWorkflow
    ) -> None:
        """The plan waits for its review. After `spyhop approve`, the phase
        after plan_review starts."""

        approved = (
            run.waiting_reason is WaitingReason.PLAN_REVIEW
            and run.approved_at is not None
            and run.status_changed_at is not None
            and run.approved_at >= run.status_changed_at
        )

        if not approved:
            if run.waiting_reason is not WaitingReason.PLAN_REVIEW:
                await self._move_card(run, worktree)

            await self._alerts.wait(
                run, WaitingReason.PLAN_REVIEW, f"review {worktree.path / PLAN_FILE}"
            )

            return

        self._runs.consume(run.id, "approve")

        phases = workflow.phases
        after = (
            phases.index("plan_review") + 1
            if "plan_review" in phases
            else phases.index("implement")
        )

        await self.enter(run, worktree, workflow, after)
