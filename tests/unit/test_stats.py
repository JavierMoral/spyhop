import dataclasses
from datetime import timedelta
from pathlib import Path

from spyhop.application.stats import CheckpointStats, Escapes, checkpoint_stats, escapes, run_stats
from spyhop.domain.enums import RunStatus
from spyhop.domain.models import RunEvent, StepRun
from tests.unit.test_supervisor import NOW, run_in


def checkpoint_run(name: str, verdict: str, minutes: int, detail: str | None = None) -> StepRun:
    return StepRun(
        id=f"c-{name}-{minutes}",
        run_id="r1",
        phase=0,
        round=1,
        name=name,
        inputs="head=abc",
        base="base",
        head="abc",
        output_file=Path("/nowhere.json"),
        unit=None,
        status="DONE",
        verdict=verdict,  # type: ignore[arg-type]
        detail=detail,
        started_at=NOW,
        finished_at=NOW + timedelta(minutes=minutes),
    )


def test_stats_count_the_runs_and_their_times() -> None:
    completed = dataclasses.replace(
        run_in(RunStatus.COMPLETED), finished_at=NOW + timedelta(hours=2), restarts=1
    )
    failed = dataclasses.replace(run_in(RunStatus.FAILED), id="r2")

    stats = run_stats(
        [completed, failed],
        {
            completed.id: [
                RunEvent(NOW + timedelta(minutes=5), "status", "RUNNING"),
                RunEvent(NOW + timedelta(minutes=40), "status", "WAITING_FOR_HUMAN plan_review"),
                RunEvent(NOW + timedelta(minutes=90), "status", "WAITING_FOR_HUMAN plan_review"),
            ]
        },
    )

    assert stats.runs_by_status == {"COMPLETED": 1, "FAILED": 1}
    assert stats.median_plan_seconds == 40 * 60
    assert stats.median_completed_seconds == 7200
    assert stats.restarts == 1


def test_checkpoint_stats_count_the_failures_and_the_accepted_failures() -> None:
    accepted = dataclasses.replace(run_in(RunStatus.COMPLETED), id="r1")
    fixed = dataclasses.replace(run_in(RunStatus.COMPLETED), id="r2")
    waiting = dataclasses.replace(run_in(RunStatus.WAITING_FOR_HUMAN), id="r3", phase=0)

    def row(run_id: str, name: str, verdict: str, minutes: int) -> StepRun:
        return dataclasses.replace(
            checkpoint_run(name, verdict, minutes), id=f"{run_id}-{name}-{minutes}", run_id=run_id
        )

    stats = checkpoint_stats(
        [accepted, fixed, waiting],
        {
            "r1": [row("r1", "security", "FAIL", 1), row("r1", "format", "PASS", 1)],
            "r2": [row("r2", "security", "FAIL", 1), row("r2", "security", "PASS", 2)],
            "r3": [row("r3", "security", "FAIL", 1)],
        },
    )

    assert stats == [
        CheckpointStats("format", runs=1, failed=0, accepted=0),
        CheckpointStats("security", runs=3, failed=3, accepted=1),
    ]


def test_escapes_count_the_events_after_the_run_finished() -> None:
    finished = NOW + timedelta(hours=2)
    reviewed = dataclasses.replace(
        run_in(RunStatus.COMPLETED), id="r1", worktree_id="w1", finished_at=finished
    )
    clean = dataclasses.replace(
        run_in(RunStatus.COMPLETED), id="r2", worktree_id="w2", finished_at=finished
    )
    failed = dataclasses.replace(run_in(RunStatus.FAILED), id="r3", worktree_id="w3")

    result = escapes(
        [reviewed, clean, failed],
        {
            "w1": [("review", finished + timedelta(days=1)), ("ci_failed", NOW)],
            "w2": [("ci_passed", finished + timedelta(days=1))],
            "w3": [("review", finished + timedelta(days=1))],
        },
    )

    assert result == Escapes(completed=2, reviewed=1, ci_failed=0)
