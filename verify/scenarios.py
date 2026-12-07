"""The scenarios of a world. Each one drives Spyhop from its entry point, the
JIRA ticket, and asserts on deterministic observables: the status of the
run, the commits of the branch, the calls to Orca, the files of the archive.
The wording of the model never decides the verdict."""

import json
import subprocess
import sys
import time
from pathlib import Path

from verify import world
from verify.ledger import transcripts

KEY = f"{world.PROJECT}-1"

LINE = "hello from spyhop"

DESCRIPTION = (
    f"Create the file hello.txt at the root of the repository. It must hold exactly one "
    f"line: {LINE}. Commit it with the message 'Add hello.txt'. Run the tests with "
    f"`sh test.sh`. Change nothing else."
)


class ScenarioFailed(Exception):
    pass


def basic(directory: Path) -> list[str]:
    """A Task ticket that goes to In Progress: Spyhop creates the worktree,
    one turn of the agent implements and commits, and the run completes.
    Then the ticket closes, and Spyhop removes the worktree, keeps the
    unmerged branch and archives the CLAUDE-*.md files. Returns the
    evidence."""

    evidence = []

    # The checks read the database and the files of the world: a run of an
    # earlier scenario would satisfy them.

    if KEY in world.read_json(directory / "jira" / "tickets.json"):
        raise ScenarioFailed(f"{directory.name} already has {KEY}: use a new world")

    world.add_ticket(directory, KEY, "Add hello.txt", DESCRIPTION)
    world.start(directory)
    progress("waiting for the first poll, which only sets the starting point")
    world.wait_for(lambda: searches(directory) >= 1, 120, "the daemon did not poll JIRA", 1)

    # A transition in the same second as the starting point can count as
    # before it.

    time.sleep(2)
    world.move_ticket(directory, KEY, "In Progress")
    progress(f"moved {KEY} to In Progress; waiting for the run (a few minutes)")

    run = wait_for_run(directory, 25 * 60)

    if run["status"] != "COMPLETED":
        raise ScenarioFailed(
            f"the run is {run['status']} ({run['waiting_reason']}): {run['error_message']}"
        )

    evidence.append(f"run {run['id']}: COMPLETED")

    [worktree] = world.query(directory, "SELECT * FROM worktrees WHERE issue_key = ?", KEY)
    branch = worktree["branch_name"]
    content = git(directory / "repo", "show", f"{branch}:hello.txt")

    if content.strip() != LINE:
        raise ScenarioFailed(f"{branch}:hello.txt holds {content!r}, not {LINE!r}")

    commits = git(directory / "repo", "log", "--oneline", f"master..{branch}").splitlines()
    evidence.append(f"branch {branch}: {len(commits)} commits; hello.txt holds {LINE!r}")
    evidence.append(f"the agent ran on {models(directory)}")

    sent = [
        call for call in world.orca_calls(directory) if call["words"][:2] == ["terminal", "send"]
    ]
    evidence.append(f"the supervisor session got {len(sent)} messages through Orca")

    world.move_ticket(directory, KEY, "Done")
    progress(f"moved {KEY} to Done; waiting for the removal of the worktree")
    world.wait_for(
        lambda: worktree_status(directory) == "REMOVED",
        120,
        f"the worktree is {worktree_status(directory)}, not REMOVED",
        1,
    )

    if not Path(worktree["path"]).exists():
        evidence.append(f"{worktree['path']} is removed")
    else:
        raise ScenarioFailed(f"{worktree['path']} still exists")

    if git(directory / "repo", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
        evidence.append(f"the unmerged branch {branch} is kept")
    else:
        raise ScenarioFailed(f"the unmerged branch {branch} is gone")

    archived = sorted(
        (directory / "Documents" / "spyhop" / "worktrees" / KEY).glob("*/CLAUDE-*.md")
    )

    if not archived:
        raise ScenarioFailed("no CLAUDE-*.md file is in the archive of the world")

    evidence.append(f"archived: {', '.join(path.name for path in archived)}")

    return evidence


def wait_for_run(directory: Path, seconds: float) -> dict[str, str]:
    """The run of the ticket, once it is finished or waits for a person."""

    deadline = time.monotonic() + seconds
    last = None

    while time.monotonic() < deadline:
        rows = world.query(
            directory,
            "SELECT * FROM automation_runs WHERE issue_key = ? ORDER BY created_at DESC LIMIT 1",
            KEY,
        )

        if rows:
            run = dict(rows[0])

            if run["status"] != last:
                progress(f"run {run['id']}: {run['status']}")
                last = run["status"]

            if run["status"] in ("COMPLETED", "FAILED", "CANCELLED", "WAITING_FOR_HUMAN"):
                return run

        time.sleep(5)

    raise ScenarioFailed(f"the run did not finish in {seconds / 60:g} minutes (last: {last})")


def worktree_status(directory: Path) -> str | None:
    rows = world.query(directory, "SELECT status FROM worktrees WHERE issue_key = ?", KEY)

    return rows[0]["status"] if rows else None


def searches(directory: Path) -> int:
    return sum(
        1 for request in world.jira_requests(directory) if request["path"].endswith("/search/jql")
    )


def models(directory: Path) -> str:
    """The models in the transcripts of the agent: the proof that the cheap
    model really ran."""

    found = set()

    for folder in transcripts(directory):
        for transcript in folder.glob("*.jsonl"):
            for line in transcript.read_text().splitlines():
                event = json.loads(line)
                message = event.get("message")

                # Only the answers of the model name it. Other text, such as
                # the system prompt, can name other models.

                if event.get("type") == "assistant" and isinstance(message, dict):
                    found.add(str(message.get("model")))

    return ", ".join(sorted(found)) or "no model found in the transcripts"


def git(repository: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *arguments], capture_output=True, text=True, check=False
    ).stdout


def progress(message: str) -> None:
    print(f"[verify] {message}", file=sys.stderr, flush=True)
