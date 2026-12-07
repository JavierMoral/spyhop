"""A verify world: an isolated place where a real Spyhop daemon runs real
Claude turns in real systemd units, against a fake JIRA and a fake Orca.

    <world>/world.json      birth, the checkout under test, the refs of origin
    <world>/repo/           a scratch project with a commit on master
    <world>/origin.git/     its origin, a local bare repository
    <world>/worktrees/      where the fake Orca creates the worktrees
    <world>/bin/            orca-ide and notify-send of the world
    <world>/jira/           the tickets and the requests of the fake JIRA
    <world>/orca/           the state and the calls of the fake Orca
    <world>/config/ state/ data/ Documents/   the XDG directories of Spyhop
    <world>/logs/           the logs of the daemon and of the fake JIRA

The daemon gets the XDG directories of the world, so its configuration, its
database and its archive stay in the world. systemd starts the units of the
steps with the environment of the user manager, and Spyhop gives them only
SPYHOP_CONFIG and XDG_STATE_HOME of the world: the `spyhop` commands and hooks
of the agent then use the world, and git and gh keep their real
configuration. The units run `claude` with the real HOME, because Claude Code
needs its login.
"""

import json
import os
import secrets
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from spyhop.config.credentials import write_env_file
from verify.fake_jira import CATEGORIES

CHECKOUT = Path(__file__).resolve().parents[1]

PROJECT = "VFY"

MODEL = "haiku"

# The fake JIRA takes any credentials.

CREDENTIALS = {"JIRA_API_USER": "verify@example.invalid", "JIRA_API_TOKEN": "verify-token"}


def root() -> Path:
    """Resolved, because Git and Claude Code give the resolved paths of the
    worktrees."""

    return (Path(os.environ.get("TMPDIR") or "/tmp") / "spyhop-verify").resolve()


def world_dir(world_id: str) -> Path:
    directory = root() / world_id

    if not (directory / "world.json").is_file():
        raise SystemExit(f"no world {world_id} in {root()}")

    return directory


def create() -> str:
    """Creates a world and returns its id."""

    world_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    directory = root() / world_id
    repository = directory / "repo"
    origin = directory / "origin.git"

    for name in ("bin", "jira", "orca", "logs", "worktrees", "config", "state", "data"):
        (directory / name).mkdir(parents=True)

    run(["git", "init", "--quiet", "--bare", "--initial-branch=master", str(origin)])
    run(["git", "init", "--quiet", "--initial-branch=master", str(repository)])
    (repository / "README.md").write_text(
        "A scratch project of a Spyhop verify world. Run the tests with `sh test.sh`.\n"
    )

    # A turn that makes commits must give the test commands that it ran.

    (repository / "test.sh").write_text(
        "#!/bin/sh\n# Each line of a .txt file at the root ends with a newline.\n"
        'for file in *.txt; do [ ! -e "$file" ] || [ -z "$(tail -c 1 "$file")" ] || exit 1; done\n'
        'echo "tests passed"\n'
    )
    run(["git", "-C", str(repository), "add", "README.md", "test.sh"])
    run(
        [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=Spyhop Verify",
            "-c",
            "user.email=verify@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "Start the project",
        ]
    )
    run(["git", "-C", str(repository), "remote", "add", "origin", str(origin)])
    run(["git", "-C", str(repository), "push", "--quiet", "origin", "master"])
    run(["git", "-C", str(repository), "fetch", "--quiet", "origin"])

    write_json(directory / "jira" / "tickets.json", {})
    write_json(
        directory / "orca" / "state.json",
        {
            "repos": {
                str(repository): {
                    "id": f"repo-{world_id}",
                    "path": str(repository),
                    "worktreeBasePath": str(directory / "worktrees"),
                }
            },
            "worktrees": {},
            "terminals": {},
        },
    )
    write_script(
        directory / "bin" / "orca-ide",
        f'exec "{sys.executable}" -I "{CHECKOUT / "verify" / "fake_orca.py"}" '
        f'"{directory / "orca"}" "$@"',
    )
    write_script(
        directory / "bin" / "notify-send",
        f'printf "%s\\n" "$*" >> "{directory / "logs" / "notifications.log"}"',
    )
    (directory / "config" / "spyhop").mkdir()
    (directory / "config" / "spyhop" / "config.yaml").write_text(
        yaml.safe_dump(configuration(directory), sort_keys=False)
    )
    # The `spyhop` commands of the agents read the credentials from this file.

    write_env_file(directory / "config" / "spyhop" / "env", CREDENTIALS)
    (directory / "config" / "user-dirs.dirs").write_text(
        f'XDG_DOCUMENTS_DIR="{directory / "Documents"}"\n'
    )
    write_json(
        directory / "world.json",
        {
            "id": world_id,
            "born": time.time(),
            "checkout": str(CHECKOUT),
            "origin_refs": refs(origin),
        },
    )

    return world_id


def configuration(directory: Path) -> dict[str, Any]:
    """The configuration of the daemon. `start` gives it the port of the fake
    JIRA."""

    return {
        "application": {
            "polling_interval": 10,
            "max_concurrent_agents": 1,
            "min_free_disk_gb": 0,
            "dry_run": False,
        },
        "jira": {"base_url": "http://127.0.0.1"},
        "repositories": {
            "main": {
                "path": str(directory / "repo"),
                "default_base_branch": "master",
                "build_commands": ["sh test.sh"],
            }
        },
        "projects": {
            PROJECT: {
                "workflows": {
                    "Task": {
                        "name": "technical_task",
                        "trigger_statuses": ["In Progress"],
                        "repository": "main",
                        "prompt": "technical_task.md",
                        "plan_review": False,
                    }
                }
            }
        },
        "agents": {
            "plan_model": MODEL,
            "model": MODEL,
            "effort": "low",
            "implement_timeout_minutes": 20,
        },
        "orca": {"executable": str(directory / "bin" / "orca-ide")},
        # The `spyhop` commands of the agents get SPYHOP_CONFIG but not the
        # XDG_CONFIG_HOME of the world, so the file is named here.
        "service": {"env_file": str(directory / "config" / "spyhop" / "env")},
    }


def environment(directory: Path) -> dict[str, str]:
    """The environment of a command of the world. The checkout's spyhop comes
    first in PATH, so the units run the build under test."""

    return {
        **os.environ,
        "PATH": os.pathsep.join(
            [str(directory / "bin"), str(CHECKOUT / ".venv" / "bin"), os.environ["PATH"]]
        ),
        "XDG_CONFIG_HOME": str(directory / "config"),
        "XDG_STATE_HOME": str(directory / "state"),
        "XDG_DATA_HOME": str(directory / "data"),
        "XDG_DOCUMENTS_DIR": str(directory / "Documents"),
        "SPYHOP_CONFIG": str(directory / "config" / "spyhop" / "config.yaml"),
        **CREDENTIALS,
    }


def add_ticket(directory: Path, key: str, summary: str, description: str) -> None:
    tickets = read_json(directory / "jira" / "tickets.json")
    tickets[key] = {
        "summary": summary,
        "description": description,
        "type": "Task",
        "status": "To Do",
        "updated": jira_time(),
        "histories": [],
    }
    write_json(directory / "jira" / "tickets.json", tickets)


def move_ticket(directory: Path, key: str, status: str) -> None:
    if status not in CATEGORIES:
        raise SystemExit(f"unknown status {status}; use one of {', '.join(CATEGORIES)}")

    tickets = read_json(directory / "jira" / "tickets.json")
    ticket = tickets[key]
    now = jira_time()

    ticket["histories"].append(
        {
            "id": str(sum(len(other["histories"]) for other in tickets.values()) + 1),
            "created": now,
            "items": [{"field": "status", "fromString": ticket["status"], "toString": status}],
        }
    )
    ticket["status"] = status
    ticket["updated"] = now
    write_json(directory / "jira" / "tickets.json", tickets)


def start(directory: Path) -> None:
    """Starts the fake JIRA and the daemon in the background."""

    if running(directory):
        raise SystemExit(f"{directory.name} already runs: stop it first")

    jira, port = start_jira(directory)
    config_file = directory / "config" / "spyhop" / "config.yaml"
    config = yaml.safe_load(config_file.read_text())
    config["jira"]["base_url"] = f"http://127.0.0.1:{port}"
    config_file.write_text(yaml.safe_dump(config, sort_keys=False))

    daemon = subprocess.Popen(
        [str(CHECKOUT / ".venv" / "bin" / "spyhop"), "run", "-v"],
        cwd=directory,
        env=environment(directory),
        stdout=(directory / "logs" / "daemon.log").open("a"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    write_json(directory / "pids.json", {"jira": jira.pid, "daemon": daemon.pid})


def start_jira(directory: Path) -> tuple[subprocess.Popen[bytes], int]:
    """Starts the fake JIRA and returns it with its port. The server chooses
    a free port and writes it to a file, so no other process can take the
    port first."""

    port_file = directory / "jira" / "port"
    log = directory / "logs" / "jira.log"
    port_file.unlink(missing_ok=True)

    jira = subprocess.Popen(
        [sys.executable, "-I", str(CHECKOUT / "verify" / "fake_jira.py"), str(directory / "jira")],
        cwd=directory,
        stdout=log.open("a"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    wait_for(
        lambda: port_file.is_file() or jira.poll() is not None, 10, "the fake JIRA did not start"
    )

    if jira.poll() is not None:
        raise SystemExit(f"the fake JIRA stopped; see {log}")

    return jira, int(port_file.read_text())


def stop(directory: Path) -> None:
    """Stops the processes of the world. A process that has the PID of one of
    them, but does not run in the world, is not touched."""

    pids = directory / "pids.json"

    if not pids.is_file():
        return

    for pid in read_json(pids).values():
        if not owned(pid, directory):
            continue

        os.kill(pid, signal.SIGTERM)
        wait_for(lambda pid=pid: not alive(pid), 30, f"process {pid} did not stop")

    pids.unlink()


def running(directory: Path) -> list[int]:
    """The processes of the world that still run."""

    pids = directory / "pids.json"

    if not pids.is_file():
        return []

    return [pid for pid in read_json(pids).values() if owned(pid, directory)]


def owned(pid: int, directory: Path) -> bool:
    """Whether the process runs and belongs to the world: the processes of a
    world start in its directory. After a crash, the PID can go to another
    process."""

    try:
        return alive(pid) and Path(f"/proc/{pid}/cwd").resolve() == directory.resolve()
    except OSError:
        return False


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False

    # A child that exited and that nobody waited for is a zombie: it does not run.

    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except (OSError, IndexError):
        return False


def database(directory: Path) -> sqlite3.Connection | None:
    path = directory / "state" / "spyhop" / "spyhop.db"

    if not path.is_file():
        return None

    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    connection.row_factory = sqlite3.Row

    return connection


def query(directory: Path, sql: str, *parameters: Any) -> list[sqlite3.Row]:
    connection = database(directory)

    if connection is None:
        return []

    with connection:
        return connection.execute(sql, parameters).fetchall()


def jira_requests(directory: Path) -> list[dict[str, Any]]:
    return read_lines(directory / "jira" / "requests.jsonl")


def orca_calls(directory: Path) -> list[dict[str, Any]]:
    return read_lines(directory / "orca" / "calls.jsonl")


def refs(repository: Path) -> dict[str, str]:
    output = run(
        ["git", "-C", str(repository), "for-each-ref", "--format=%(refname) %(objectname)"]
    )

    return dict(line.split(" ", 1) for line in output.splitlines())


def jira_time() -> str:
    """Now, as JIRA writes a time: 2026-11-01T10:15:30.123+0000."""

    now = datetime.now(UTC)

    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}+0000"


def wait_for(condition: Any, seconds: float, message: str, interval: float = 0.2) -> None:
    deadline = time.monotonic() + seconds

    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError(message)

        time.sleep(interval)


def run(command: list[str], **kwargs: Any) -> str:
    return str(subprocess.run(command, capture_output=True, text=True, check=True, **kwargs).stdout)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def write_json(path: Path, data: Any) -> None:
    """Writes the file at once, so the fake JIRA never reads half a file."""

    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(data, indent=2))
    partial.replace(path)


def read_lines(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []

    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
