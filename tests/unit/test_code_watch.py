import os
from pathlib import Path

from spyhop.infrastructure.process.code_watch import QUIET, CodeWatch


def touch(file: Path, at: float) -> None:
    file.write_text("x = 1\n")
    os.utime(file, (at, at))


def watch(root: Path, now: list[float], starts: list[bool]) -> CodeWatch:
    return CodeWatch(root, lambda: starts.pop(0), lambda: now[0])


def test_a_change_of_the_code_starts_the_daemon_again_after_a_quiet_time(
    tmp_path: Path,
) -> None:
    touch(tmp_path / "daemon.py", 1000)
    now = [1000.0]
    code = watch(tmp_path, now, [True])

    assert not code.changed()

    touch(tmp_path / "daemon.py", 2000)
    now[0] = 2000 + QUIET / 2

    assert not code.changed()

    now[0] = 2000 + QUIET

    assert code.changed()


def test_new_code_that_does_not_start_keeps_the_old_code(tmp_path: Path) -> None:
    touch(tmp_path / "daemon.py", 1000)
    now = [1000.0]
    starts = [False]
    code = watch(tmp_path, now, starts)

    touch(tmp_path / "daemon.py", 2000)
    now[0] = 3000

    assert not code.changed()
    assert not code.changed()  # the same code is not checked again

    starts.append(True)
    touch(tmp_path / "daemon.py", 2500)

    assert code.changed()


def test_a_new_file_is_a_change(tmp_path: Path) -> None:
    touch(tmp_path / "daemon.py", 1000)
    now = [3000.0]
    code = watch(tmp_path, now, [True])

    touch(tmp_path / "new.py", 1500)

    assert code.changed()
