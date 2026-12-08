"""Finds a change of the Python code of Spyhop while the daemon runs.

The templates and the agents are read from disk each time, but the Python
code stays the code of the start. After an update, new templates can then
need new code, so the daemon starts again with the new code. It waits until
the files do not change for QUIET seconds, and it starts again only when the
new code starts.
"""

import logging
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

_log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]

QUIET = 60.0

_CHECK_TIME_LIMIT = 120


def new_code_starts() -> bool:
    """Whether `spyhop --help` runs with the code on disk."""

    try:
        completed = subprocess.run(
            [sys.executable, "-m", "spyhop", "--help"],
            capture_output=True,
            timeout=_CHECK_TIME_LIMIT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False

    return completed.returncode == 0


class CodeWatch:
    def __init__(
        self,
        root: Path = ROOT,
        starts: Callable[[], bool] = new_code_starts,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._root = root
        self._starts = starts
        self._now = now
        self._version = self._read()
        self._refused: dict[str, float] | None = None

    def changed(self) -> bool:
        """Whether the daemon must start again with new code."""

        version = self._read()

        if version in (self._version, self._refused) or not version:
            return False

        if self._now() - max(version.values()) < QUIET:
            return False

        if not self._starts():
            _log.warning("The code of Spyhop changed, but it does not start; the old code runs")

            self._refused = version

            return False

        return True

    def _read(self) -> dict[str, float]:
        version = {}

        for file in self._root.rglob("*.py"):
            try:
                version[str(file)] = file.stat().st_mtime
            except OSError:
                continue

        return version
