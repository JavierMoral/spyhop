"""Runs the steps of a run in systemd user units, outside the Spyhop service.

Each step is a row that Spyhop stores before its unit starts. The unit runs
`spyhop steps exec`, which writes the result of the agent to the output file
of the row, and its steps to a log file next to it. The unit has a fixed
name, and its command does nothing when another one runs for the same row
or its result exists, so a step never runs twice.

When a usage limit of the account stops the agent, the step starts again
after LIMIT_DELAY, and again while the limit lasts. Its result does not count.

A unit that stops without a result does not wait for the timeout. When the
unit started in an earlier boot of the machine, a restart of the machine
stopped it, and the unit starts again. Otherwise the step ends without a
result.
"""

import fcntl
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from spyhop.application.checkpoint_reports import read_output, usage_limit
from spyhop.domain.clock import Clock, utc_now
from spyhop.domain.exceptions import UnitError
from spyhop.domain.models import StepRun
from spyhop.domain.protocols import UnitGateway
from spyhop.infrastructure.persistence.repositories import StepRunRepository

_log = logging.getLogger(__name__)

UNIT_PREFIX = "spyhop-checkpoint-"

BOOT_ID_FILE = Path("/proc/sys/kernel/random/boot_id")

LIMIT_DELAY = timedelta(minutes=15)


def unit_pattern(run_id: str) -> str:
    """The units of the steps of a run."""

    return f"{UNIT_PREFIX}{run_id}-*"


def log_file(row: StepRun) -> Path:
    return row.output_file.with_suffix(".log")


def limit_file(row: StepRun) -> Path:
    """The time and the message of the usage limit that stopped the step."""

    return row.output_file.with_suffix(".limit.json")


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
        stall: timedelta | None = None,
    ) -> None:
        self._rows = rows
        self._units = units
        self._spyhop = spyhop
        self._timeout = timeout
        self._now = now
        self._stall = stall
        self._log_sizes: dict[str, tuple[int, datetime]] = {}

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
        from the start of the unit. With a stall time, also stops the unit
        when its log did not change for that time."""

        timeout = limit or self._timeout
        limited = self._limited(row)

        if limited is not None:
            return limited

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

        reason = self._stopped_reason(row, timeout)

        if reason is None:
            return Poll("running")

        try:
            await self._units.stop(row.unit)
        except UnitError as error:
            _log.warning("%s: %s", row.name, error)

        if _still_runs(row.output_file):
            return Poll(
                "blocked",
                f"{'checkpoint' if row.kind == 'check' else 'turn of'} {row.name} has "
                f"{reason} and its "
                f"process still runs; stop it with `systemctl --user stop {row.unit}`",
            )

        return Poll("timeout", reason)

    def _stopped_reason(self, row: StepRun, timeout: timedelta) -> str | None:
        """Why the unit of the row must stop, or None."""

        now = self._now()

        if now - row.started_at > timeout:
            return f"no result after {timeout}"

        if self._stall is None:
            return None

        try:
            size = log_file(row).stat().st_size
        except OSError:
            size = 0

        last_size, since = self._log_sizes.get(row.id, (-1, now))

        if size != last_size:
            self._log_sizes[row.id] = (size, now)

            return None

        if now - since > self._stall:
            return f"no result, and its log did not change for {self._stall}"

        return None

    async def stop_ended(self) -> None:
        """Stops the turns of the runs that ended, and marks those steps as
        stopped. A checkpoint is not stopped: an exclusive one changes the
        worktree and restores it only at its end. It is marked as stopped
        when its unit ends."""

        for row in self._rows.running_of_ended_runs():
            if row.kind == "check":
                if row.unit is not None and await self._is_active(row.unit):
                    continue
            elif row.unit is not None:
                try:
                    await self._units.stop(row.unit)
                except UnitError as error:
                    _log.warning("%s: %s", row.name, error)

                    continue

            self._rows.stop(row.id, "the run ended while the step ran")

            _log.info("%s: stopped, because its run ended", row.unit or row.name)

    def _limited(self, row: StepRun) -> Poll | None:
        """``running`` while a usage limit stops the step, ``unstarted`` when
        the step can start again, or None without a usage limit."""

        marker = limit_file(row)

        if row.output_file.is_file():
            message = usage_limit(read_output(row.output_file))

            if message is None:
                return None

            marker.write_text(json.dumps({"at": self._now().isoformat(), "message": message}))
            row.output_file.unlink()

            _log.warning("%s: %s; the step starts again in %s", row.name, message, LIMIT_DELAY)

            return Poll("running")

        try:
            since = datetime.fromisoformat(json.loads(marker.read_text())["at"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

        if self._now() - since < LIMIT_DELAY:
            return Poll("running")

        marker.unlink()

        return Poll("unstarted")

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
