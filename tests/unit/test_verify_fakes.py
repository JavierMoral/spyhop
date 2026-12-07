"""The fakes of a verify world must answer the real clients of Spyhop. These
tests drive the fake Orca and the fake JIRA through OrcaClient and
JiraClient, so a change of a client that a fake does not follow fails here,
not in a long scenario."""

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from spyhop.application.janitor import closed_tickets_jql
from spyhop.config.credentials import JiraCredentials
from spyhop.config.settings import CleanupSettings
from spyhop.domain.exceptions import OrcaCommandError
from spyhop.infrastructure.jira.client import JiraClient
from spyhop.infrastructure.jira.mapping import SEARCH_FIELDS, to_issue
from spyhop.infrastructure.orca.client import OrcaClient
from spyhop.infrastructure.orca.discovery import find_orca_executable
from verify import world


@pytest.fixture(scope="module")
def directory(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TMPDIR", str(tmp_path_factory.mktemp("worlds")))

        yield world.world_dir(world.create())


@pytest.fixture
def orca(directory: Path) -> OrcaClient:
    executable = find_orca_executable(directory / "bin" / "orca-ide")

    return OrcaClient(executable, directory, startup_timeout=30, operation_timeout=30)


@pytest.fixture(scope="module")
def jira(directory: Path) -> Iterator[str]:
    server, port = world.start_jira(directory)

    yield f"http://127.0.0.1:{port}"

    server.terminate()
    server.wait()


async def test_the_fake_orca_creates_shows_and_removes_a_worktree(
    directory: Path, orca: OrcaClient
) -> None:
    repository = directory / "repo"

    await orca.ensure_ready()

    assert await orca.worktree_base_path(repository) == directory / "worktrees"

    created = await orca.create_worktree(repository, "VFY-7", "master", "VFY-7", "inherit")

    assert created.path == directory / "worktrees" / "VFY-7"
    assert created.branch == "VFY-7"
    assert (await orca.find_worktree_by_reference("VFY-7")) == created

    terminal = await orca.create_terminal(created.id, "spyhop", "claude")

    assert terminal.handle is not None and terminal.pane_key is not None
    assert await orca.find_terminal(created.id, terminal.pane_key) == terminal.handle

    await orca.send_prompt(terminal.handle, "[spyhop] hello")
    await orca.mark_card(created.id, "needs you")

    assert (await orca.show_worktree(created.id)).unread
    assert await orca.close_terminals(created.id) == 1

    (created.path / "new.txt").write_text("x")

    with pytest.raises(OrcaCommandError):
        await orca.remove_worktree(created.id)

    commit_all(created.path)

    removed = await orca.remove_worktree(created.id)

    assert removed.preserved_branch == "VFY-7"
    assert not created.path.exists()
    assert await orca.find_worktree_by_reference("VFY-7") is None


async def test_the_fake_jira_gives_a_transition_and_a_closed_ticket(
    directory: Path, jira: str
) -> None:
    world.add_ticket(directory, "VFY-8", "A ticket", "Do it.")
    world.move_ticket(directory, "VFY-8", "In Progress")

    async with JiraClient(jira, JiraCredentials("user", "token"), timeout=10) as client:
        assert (await client.myself()).account_id == "verify-account"

        jql = 'project in ("VFY") AND assignee = currentUser()'
        [found] = [
            to_issue(payload)
            for payload in await client.search(jql, SEARCH_FIELDS)
            if payload["key"] == "VFY-8"
        ]

        assert found.status == "In Progress"
        assert [change.to_status for change in found.status_changes] == ["In Progress"]
        assert (await client.issue("VFY-8", ["summary"]))["fields"]["summary"] == "A ticket"

        closed = closed_tickets_jql(["VFY-8"], CleanupSettings())

        assert await client.search(closed, ["status"], changelog=False) == []

        world.move_ticket(directory, "VFY-8", "Done")

        assert [
            issue["key"] for issue in await client.search(closed, ["status"], changelog=False)
        ] == ["VFY-8"]


def commit_all(path: Path) -> None:
    subprocess.run(["git", "-C", str(path), "add", "--all"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
        check=True,
    )
