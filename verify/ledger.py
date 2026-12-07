"""The ledger of a world: what its runs left behind. Each check counts only
what it can tie to the world, because the real Spyhop service and other
worlds can run on the same machine. A leak makes `verify ledger` exit 1."""

import json
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_documents_path, user_state_path

from verify.world import PROJECT, jira_requests, query, read_json, refs, running

# The search of JIRA is a POST that only reads.

SEARCH = ("POST", "/rest/api/3/search/jql")


@dataclass
class Ledger:
    sections: dict[str, list[str]] = field(default_factory=dict)
    leaks: list[str] = field(default_factory=list)

    def note(self, section: str, line: str) -> None:
        self.sections.setdefault(section, []).append(line)

    def leak(self, section: str, line: str) -> None:
        self.note(section, f"LEAK: {line}")
        self.leaks.append(f"{section}: {line}")

    def clean(self, section: str) -> bool:
        """Whether the section has no leak."""

        return not any(leak.startswith(f"{section}: ") for leak in self.leaks)


def build(directory: Path) -> Ledger:
    ledger = Ledger()
    world = read_json(directory / "world.json")

    _processes(directory, ledger)
    _git(directory, world, ledger)
    _worktrees(directory, ledger)
    _units(directory, ledger)
    _jira(directory, ledger)
    _host(directory, ledger)
    _tools(directory, ledger)

    return ledger


def write(directory: Path, ledger: Ledger) -> Path:
    number = len(list(directory.glob("LEDGER-*.md"))) + 1
    path = directory / f"LEDGER-{number}.md"
    lines = [f"# Ledger {number} of {directory.name}", ""]

    for section, notes in ledger.sections.items():
        lines += [f"## {section}", "", *(f"- {note}" for note in notes), ""]

    lines.append(f"{len(ledger.leaks)} leaks.")
    path.write_text("\n".join(lines) + "\n")

    return path


def _processes(directory: Path, ledger: Ledger) -> None:
    section = "(a) Processes"

    for pid in running(directory):
        ledger.leak(section, f"process {pid} of the world still runs; run `verify stop` first")

    if ledger.clean(section):
        ledger.note(section, "the daemon and the fake JIRA are stopped")


def _git(directory: Path, world: dict[str, object], ledger: Ledger) -> None:
    section = "(b) Git"
    born = world["origin_refs"]
    now = refs(directory / "origin.git")

    if now == born:
        ledger.note(section, "origin has the refs of the birth of the world: nothing was pushed")
    else:
        ledger.leak(section, f"the refs of origin changed: {born} -> {now}")

    repository = directory / "repo"
    branches = subprocess.run(
        ["git", "-C", str(repository), "for-each-ref", "--format=%(refname:short)", "refs/heads"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()

    for branch in branches:
        log = subprocess.run(
            ["git", "-C", str(repository), "log", "--oneline", f"master..{branch}"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        ledger.note(section, f"branch {branch}: {log.count(chr(10)) + 1 if log else 0} commits")


def _worktrees(directory: Path, ledger: Ledger) -> None:
    section = "(c) Worktrees"
    listed = subprocess.run(
        ["git", "-C", str(directory / "repo"), "worktree", "list", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    paths = {
        Path(line.removeprefix("worktree "))
        for line in listed.splitlines()
        if line.startswith("worktree ")
    } - {directory / "repo"}
    active = {
        Path(row["path"]): row["status"]
        for row in query(directory, "SELECT path, status FROM worktrees WHERE status != 'REMOVED'")
    }

    for path in sorted(paths | active.keys()):
        if path not in active:
            ledger.leak(section, f"{path} is a Git worktree that Spyhop does not know")
        elif path not in paths:
            ledger.leak(section, f"Spyhop keeps {path} as {active[path]}, but Git has no worktree")
        else:
            ledger.note(section, f"{path}: {active[path]}")

    for orphan in sorted((directory / "worktrees").iterdir()):
        if orphan not in paths:
            ledger.leak(section, f"{orphan} stays on the disk without a Git worktree")

    if not paths and not active:
        ledger.note(section, "no worktree is left")


def _units(directory: Path, ledger: Ledger) -> None:
    section = "(d) Units"
    units = [row["unit"] for row in query(directory, "SELECT unit FROM step_runs") if row["unit"]]
    running = 0

    for unit in units:
        state = subprocess.run(
            ["systemctl", "--user", "is-active", unit], capture_output=True, text=True, check=False
        ).stdout.strip()

        if state in ("active", "activating", "deactivating", "reloading"):
            ledger.leak(section, f"{unit} is {state}")
            running += 1

    if not running:
        ledger.note(section, f"{len(units)} units of the world ran, and none of them still runs")


def _jira(directory: Path, ledger: Ledger) -> None:
    section = "(e) JIRA"
    requests = jira_requests(directory)
    writes = [
        request
        for request in requests
        if request["method"] != "GET" and (request["method"], request["path"]) != SEARCH
    ]

    for request in writes:
        ledger.leak(section, f"Spyhop sent {request['method']} {request['path']}")

    if not writes:
        ledger.note(section, f"{len(requests)} requests, and all of them read")


def _host(directory: Path, ledger: Ledger) -> None:
    """The real state of Spyhop on this machine must not know the tickets of
    the world. Their project exists only in worlds."""

    section = "(f) Host"

    for database in sorted(user_state_path("spyhop").glob("*.db")):
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)

            with connection:
                count = connection.execute(
                    "SELECT COUNT(*) FROM automation_runs WHERE issue_key LIKE ?",
                    (f"{PROJECT}-%",),
                ).fetchone()[0]
        except sqlite3.Error as error:
            ledger.note(section, f"cannot read {database}: {error}")

            continue

        if count:
            ledger.leak(section, f"{database} has {count} runs of {PROJECT} tickets")

    archive = user_documents_path() / "spyhop" / "worktrees"

    for copy in sorted(archive.glob(f"{PROJECT}-*")) if archive.is_dir() else []:
        ledger.leak(section, f"{copy} is an archive of a world ticket")

    for transcript in transcripts(directory):
        ledger.note(
            section,
            f"Claude transcripts of the world in {transcript} (expected: the units use the "
            "real HOME; `verify cleanup` removes them)",
        )

    if ledger.clean(section):
        ledger.note(section, "the real state of Spyhop does not know the world")


def transcripts(directory: Path) -> list[Path]:
    """The directories of ~/.claude/projects that Claude Code made for paths
    of the world. Claude Code writes the path with '-' for each character
    that is not a letter or a digit."""

    projects = Path.home() / ".claude" / "projects"
    encoded = "".join(character if character.isalnum() else "-" for character in str(directory))

    return sorted(projects.glob(f"{encoded}*")) if projects.is_dir() else []


def _tools(directory: Path, ledger: Ledger) -> None:
    """The agents of the world use the real HOME, so they get the MCP servers
    and the claude.ai connectors of the user, such as a JIRA connector. A call
    to one of them leaves the world."""

    section = "(g) Tools"
    calls = 0

    for stream in sorted((directory / "state").rglob("*.stream.jsonl")):
        for name in tool_names(stream):
            calls += 1

            if name.startswith("mcp__"):
                ledger.leak(section, f"{stream.name} called {name}, outside the world")

    if ledger.clean(section):
        ledger.note(section, f"{calls} tool calls of the agents, and none left the world")


def tool_names(stream: Path) -> list[str]:
    names = []

    for line in stream.read_text().splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue

        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue

        for content in (event.get("message") or {}).get("content") or []:
            if isinstance(content, dict) and content.get("type") == "tool_use":
                names.append(str(content.get("name")))

    return names
