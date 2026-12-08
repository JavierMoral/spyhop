"""`spyhop stats`: what the runs of a period took, from the database. The
executions of the agents are in the history of executions.

The checkpoint and escape counts help to decide which checkpoints to keep,
change or remove: a checkpoint whose FAIL the person often accepts makes
noise, and a review or a CI failure after a completed run is a problem that
the pipeline did not find."""

import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from spyhop.domain.enums import RunStatus, WaitingReason
from spyhop.domain.models import AutomationRun, RunEvent, StepRun


@dataclass(frozen=True)
class Stats:
    runs_by_status: dict[str, int]
    # From the start of the run to the first wait for the review of its plan.
    median_plan_seconds: float | None
    median_completed_seconds: float | None
    restarts: int


def run_stats(
    runs: Sequence[AutomationRun], events: Mapping[str, Sequence[RunEvent]] | None = None
) -> Stats:
    completed = [
        (run.finished_at - run.created_at).total_seconds()
        for run in runs
        if run.status is RunStatus.COMPLETED and run.finished_at is not None
    ]
    plan_review = f"{RunStatus.WAITING_FOR_HUMAN} {WaitingReason.PLAN_REVIEW}"
    planned = [
        next(
            (
                (event.at - run.created_at).total_seconds()
                for event in (events or {}).get(run.id, [])
                if event.kind == "status" and (event.detail or "").startswith(plan_review)
            ),
            None,
        )
        for run in runs
    ]

    return Stats(
        runs_by_status=dict(Counter(str(run.status) for run in runs).most_common()),
        median_plan_seconds=_median(planned),
        median_completed_seconds=statistics.median(completed) if completed else None,
        restarts=sum(run.restarts for run in runs),
    )


def _median(values: Sequence[float | None]) -> float | None:
    known = [value for value in values if value is not None]

    return statistics.median(known) if known else None


@dataclass(frozen=True)
class CheckpointStats:
    name: str
    # The runs in which the checkpoint gave a verdict.
    runs: int
    # The runs in which it gave at least one FAIL.
    failed: int
    # The runs that went past the phase while its last verdict there was
    # FAIL: a person accepted the failed checkpoint.
    accepted: int


def checkpoint_stats(
    runs: Sequence[AutomationRun], checks: Mapping[str, Sequence[StepRun]]
) -> list[CheckpointStats]:
    """For each checkpoint, by name, from the checkpoint rows of each run,
    oldest first."""

    counts: dict[str, list[int]] = {}

    for run in runs:
        latest: dict[tuple[str, int], StepRun] = {}
        failed: set[str] = set()

        for row in checks.get(run.id, []):
            if row.status != "DONE" or row.verdict is None:
                continue

            latest[row.name, row.phase] = row

            if row.verdict == "FAIL":
                failed.add(row.name)

        accepted = {
            name
            for (name, phase), row in latest.items()
            if row.verdict == "FAIL" and (run.status is RunStatus.COMPLETED or run.phase > phase)
        }

        for name in {name for name, _ in latest}:
            count = counts.setdefault(name, [0, 0, 0])
            count[0] += 1
            count[1] += name in failed
            count[2] += name in accepted

    return [CheckpointStats(name, *count) for name, count in sorted(counts.items())]


@dataclass(frozen=True)
class Escapes:
    completed: int
    # The completed runs whose pull requests got, after the run finished, a
    # review of another person or a CI failure.
    reviewed: int
    ci_failed: int


def escapes(
    runs: Sequence[AutomationRun], pr_events: Mapping[str, Sequence[tuple[str, datetime]]]
) -> Escapes:
    """``pr_events``: the kind and the detection time of each event of the
    pull requests of each worktree."""

    completed = [
        run for run in runs if run.status is RunStatus.COMPLETED and run.finished_at is not None
    ]

    def after(run: AutomationRun, kind: str) -> bool:
        assert run.finished_at is not None

        return any(
            event_kind == kind and at >= run.finished_at
            for event_kind, at in pr_events.get(run.worktree_id or "", [])
        )

    return Escapes(
        completed=len(completed),
        reviewed=sum(after(run, "review") for run in completed),
        ci_failed=sum(after(run, "ci_failed") for run in completed),
    )
