"""`spyhop status` gives the age of each wait for a person, and `spyhop
snooze` reads until when a wait is snoozed."""

import dataclasses
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import typer

from spyhop.cli.runs import _until, _wait_age
from spyhop.domain.clock import utc_now
from spyhop.domain.enums import RunStatus, WaitingReason
from tests.unit.test_pipeline import harness_with


def test_the_age_of_a_wait_marks_an_old_wait_unless_it_is_snoozed(tmp_path: Path) -> None:
    run = dataclasses.replace(
        harness_with(tmp_path, "implement").discover(),
        status=RunStatus.WAITING_FOR_HUMAN,
        waiting_reason=WaitingReason.PLAN_REVIEW,
        status_changed_at=utc_now() - timedelta(days=4, hours=2),
    )

    assert _wait_age(run, 3).startswith(" for 4d 2h 00m  ⚠ OLD WAIT")
    assert _wait_age(run, 0) == " for 4d 2h 00m"
    assert _wait_age(run, 5) == " for 4d 2h 00m"

    snoozed = dataclasses.replace(run, snoozed_until=utc_now() + timedelta(days=1))

    assert ", snoozed until " in _wait_age(snoozed, 3)
    assert "OLD WAIT" not in _wait_age(snoozed, 3)
    assert _wait_age(dataclasses.replace(run, status=RunStatus.RUNNING), 3) == ""


def test_until_reads_a_duration_or_a_local_date() -> None:
    assert abs(_until("2d") - (utc_now() + timedelta(days=2))) < timedelta(seconds=5)
    assert abs(_until("30m") - (utc_now() + timedelta(minutes=30))) < timedelta(seconds=5)
    assert _until("2026-12-10") == datetime(2026, 12, 10).astimezone()
    assert _until("2026-12-10 09:00") == datetime(2026, 12, 10, 9).astimezone()

    with pytest.raises(typer.BadParameter):
        _until("next week")
