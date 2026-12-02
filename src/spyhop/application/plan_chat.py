"""The lock of a plan chat: a person talks with the plan session in an
interactive Claude (`spyhop plan-chat`), while the plan waits for its review.

The command holds a flock on the lock file of the run while Claude runs.
While a process holds the lock, the daemon does not follow the run, so no
headless turn resumes the same session. The lock goes when the command
stops, also after a crash."""

import fcntl
from pathlib import Path

LOCK_FILE = "plan-chat.lock"


def chat_lock(results_dir: Path, run_id: str) -> Path:
    return results_dir / run_id / LOCK_FILE


def chat_runs(lock: Path) -> bool:
    """Whether a plan chat holds ``lock``."""

    if not lock.exists():
        return False

    with lock.open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True

        fcntl.flock(file, fcntl.LOCK_UN)

    return False
