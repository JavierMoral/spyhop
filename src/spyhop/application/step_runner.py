"""Runs the steps of a run in systemd user units, outside the Spyhop service.

Each step is a row that Spyhop stores before its unit starts. The unit runs
`spyhop steps exec`, which writes the result of the agent to the output file
of the row, and its steps to a log file next to it. The unit has a fixed
name, and its command does nothing when another one runs for the same row
or its result exists, so a step never runs twice.

A unit that stops without a result does not wait for the timeout. When the
unit started in an earlier boot of the machine, a restart of the machine
stopped it, and the unit starts again. Otherwise the step ends without a
result.
"""

import fcntl
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

from spyhop.domain.clock import Clock, utc_now
from spyhop.domain.exceptions import UnitError
from spyhop.domain.models import StepRun
from spyhop.domain.protocols import UnitGateway
from spyhop.infrastructure.persistence.repositories import StepRunRepository

_log = logging.getLogger(__name__)

UNIT_PREFIX = "spyhop-checkpoint-"

BOOT_ID_FILE = Path("/proc/sys/kernel/random/boot_id")


def unit_pattern(run_id: str) -> str:
    """The units of the steps of a run."""

    return f"{UNIT_PREFIX}{run_id}-*"


def log_file(row: StepRun) -> Path:
    return row.output_file.with_suffix(".log")


def boot_id() -> str:
    """The id of the current boot of the machine."""

    return BOOT_ID_FILE.read_text().strip()


@dataclass(frozen=True)
class Poll:
    """``result``: the output file exists. ``unstarted``: Spyhop stopped
    between the row and the start of its unit, or a restart of the machine
    stopped the unit. ``timeout``: no result in time, or the unit stopped
    without a result, and the process stopped. ``blocked``: no result in time, and the
    process still runs; see ``message``. ``running``: none of these."""

    state: Literal["result", "unstarted", "timeout", "blocked", "running"]
    message: str = ""


class StepRunner:
    def __init__(
        self,
        rows: StepRunRepository,
        units: UnitGateway,
        spyhop: Path,
        timeout: timedelta,
        now: Clock = utc_now,
    ) -> None:
        self._rows = rows
        self._units = units
        self._spyhop = spyhop
        self._timeout = timeout
        self._now = now

    async def start(self, row: StepRun, arguments: Sequence[str], cwd: Path) -> None:
        """Starts the unit of the row with `spyhop steps exec` and
        ``arguments``. A second start of the unit does nothing. Raises
        UnitError when the unit does not start."""

        unit = f"{UNIT_PREFIX}{row.run_id}-{row.id}"

        await self._units.start(
            unit, [str(self._spyhop), "steps", "exec", *arguments], cwd, log_file(row)
        )

        self._rows.set_unit(row.id, unit, self._now(), boot_id())

    async def poll(self, row: StepRun, limit: timedelta | None = None) -> Poll:
        """The state of a row that runs. Stops the unit of a row without a
        result in ``limit``, or in the timeout of the runner. The time counts
        from the start of the unit."""

        timeout = limit or self._timeout

        if row.output_file.is_file():
            return Poll("result")

        if row.unit is None:
            return Poll("unstarted")

        if not await self._is_active(row.unit) and not _still_runs(row.output_file):
            # The unit can write its result just before it stops.

            if row.output_file.is_file():
                return Poll("result")

            if row.boot_id is not None and row.boot_id != boot_id():
                _log.info("%s: the unit stopped in an earlier boot; it starts again", row.name)

                return Poll("unstarted")

            return Poll("timeout", "the unit stopped without a result")

        if self._now() - row.started_at <= timeout:
            return Poll("running")

        try:
            await self._units.stop(row.unit)
        except UnitError as error:
            _log.warning("%s: %s", row.name, error)

        if _still_runs(row.output_file):
            return Poll(
                "blocked",
                f"{'checkpoint' if row.kind == 'check' else 'turn of'} {row.name} has no "
                f"result after {timeout} and its "
                f"process still runs; stop it with `systemctl --user stop {row.unit}`",
            )

        return Poll("timeout", f"no result after {timeout}")

    async def _is_active(self, unit: str) -> bool:
        """Whether the unit runs. When systemd does not answer, the unit
        counts as running, and the timeout applies."""

        try:
            return await self._units.is_active(unit)
        except UnitError as error:
            _log.warning("%s: %s", unit, error)

            return True


def _still_runs(output_file: Path) -> bool:
    """Whether `spyhop steps exec` holds the lock of the result file."""

    lock_file = output_file.parent / f"{output_file.name}.lock"

    if not lock_file.is_file():
        return False

    with lock_file.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True

        fcntl.flock(lock, fcntl.LOCK_UN)

    return False
