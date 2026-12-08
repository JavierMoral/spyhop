import sqlite3
import threading
from pathlib import Path

import pytest

from spyhop.application.work_runner import prompt_file
from spyhop.application.workflow_resolver import WorkflowResolver
from spyhop.application.worktree_provisioner import worktree_name
from spyhop.domain.enums import RunStatus, WaitingReason, WorktreeStatus
from spyhop.domain.exceptions import (
    OrcaCommandError,
    OrcaUncertainError,
)
from spyhop.infrastructure.worktree_script import (
    WorktreeRequest,
    WorktreeScriptError,
    WorktreeScriptTryAgainError,
)
from tests.factories import settings
from tests.fakes import Harness


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


async def test_first_run_creates_the_worktree_writes_context_and_launches(
    harness: Harness,
) -> None:
    run = harness.discover()

    [launched] = await harness.launcher.launch_pending()

    run = harness.run(run.id)
    worktree = harness.worktrees.find_current("LPD-1")
    [unit] = harness.units.started
    turn = harness.checkpoint_runs.last_work(run.id)

    assert launched.id == run.id
    assert run.status is RunStatus.RUNNING
    assert run.started_at is not None
    assert worktree is not None and run.worktree_id == worktree.id
    assert worktree.branch_name == "me/LPD-1"
    assert harness.orca.created == ["LPD-1"]
    assert harness.orca.display_names == {worktree.orca_worktree_id: "LPD-1 Summary of LPD-1"}
    assert (worktree.path / "CLAUDE-TASK.md").read_text().startswith("# Task: LPD-1")
    assert (worktree.path / ".claude" / "settings.local.json").exists()
    assert turn is not None and (turn.name, turn.turn) == ("plan", "launch")
    assert unit["cwd"] == worktree.path
    assert prompt_file(turn).read_text().startswith("/goal Lee CLAUDE-TASK.md")
    assert run.pipeline == ("plan", "plan_review", "implement")


@pytest.mark.parametrize(("plan_review", "model"), [(True, "opus"), (False, "sonnet")])
async def test_plan_comes_from_the_plan_model(
    tmp_path: Path, plan_review: bool, model: str
) -> None:
    config = settings(tmp_path)
    config.projects["LPD"].workflows["Bug"].plan_review = plan_review
    harness = Harness(tmp_path, config)
    harness.discover()

    await harness.launcher.launch_pending()

    [unit] = harness.units.started
    command = [str(part) for part in unit["command"]]

    assert command[command.index("--model") + 1] == model
    assert command[command.index("--effort") + 1] == "high"


async def test_task_lists_the_ticket_ancestors_up_to_the_root(harness: Harness) -> None:
    harness.tickets.parents.update({"LPD-1": "LPD-2", "LPD-2": "LPD-3"})
    harness.discover()

    await harness.launcher.launch_pending()

    worktree = harness.worktrees.find_current("LPD-1")

    assert worktree is not None
    assert (
        "- LPD-2 (Bug) · Summary of LPD-2\n- LPD-3 (Bug) · Summary of LPD-3\n"
        in (worktree.path / "CLAUDE-TASK.md").read_text()
    )


async def test_hidden_or_looping_parents_end_the_ancestor_chain(harness: Harness) -> None:
    harness.tickets.parents.update({"LPD-1": "LPD-2", "LPD-2": "LPD-1"})
    run = harness.discover()

    await harness.launcher.launch_pending()

    assert harness.tickets.calls == ["LPD-1", "LPD-2"]

    harness.finish(run.id)
    harness.tickets.calls.clear()
    harness.tickets.parents["LPD-1"] = "LPD-9"
    harness.tickets.hidden.add("LPD-9")
    second = harness.discover()

    await harness.launcher.launch_pending()

    assert harness.run(second.id).status is RunStatus.RUNNING


async def test_next_run_of_the_ticket_reuses_its_worktree(harness: Harness) -> None:
    first = harness.discover()

    await harness.launcher.launch_pending()
    harness.finish(first.id)

    second = harness.discover()

    await harness.launcher.launch_pending()

    assert harness.run(second.id).status is RunStatus.RUNNING
    assert harness.run(second.id).worktree_id == harness.run(first.id).worktree_id
    assert harness.orca.created == ["LPD-1"]
    assert len(harness.units.started) == 2

    worktree = harness.worktrees.find_current("LPD-1")

    # Only the worktree that the second run uses again is refreshed.
    assert worktree is not None
    assert harness.refreshed == [(worktree.path, worktree.branch_name)]


async def test_worktree_linked_in_orca_is_adopted(harness: Harness) -> None:
    existing = harness.orca.add_worktree("LPD-1", reference="LPD-1")
    run = harness.discover()

    await harness.launcher.launch_pending()

    worktree = harness.worktrees.find_current("LPD-1")

    assert harness.orca.created == []
    assert worktree is not None and worktree.orca_worktree_id == existing.id
    assert harness.run(run.id).status is RunStatus.RUNNING
    assert harness.refreshed == [(existing.path, existing.branch)]


async def test_worktree_removed_behind_spyhops_back_is_replaced(harness: Harness) -> None:
    first = harness.discover()

    await harness.launcher.launch_pending()
    harness.finish(first.id)

    old = harness.worktrees.find_current("LPD-1")

    assert old is not None

    del harness.orca.worktrees[old.orca_worktree_id]
    del harness.orca.references["LPD-1"]

    second = harness.discover()

    await harness.launcher.launch_pending()

    replacement = harness.worktrees.find_current("LPD-1")

    assert harness.worktrees.get(old.id).status is WorktreeStatus.REMOVED  # type: ignore[union-attr]
    assert replacement is not None and replacement.id != old.id
    assert harness.run(second.id).status is RunStatus.RUNNING


async def test_runs_wait_while_orca_is_unavailable(harness: Harness) -> None:
    run = harness.discover()
    harness.orca.unavailable = True

    assert await harness.launcher.launch_pending() == []
    assert harness.run(run.id).status is RunStatus.DISCOVERED
    assert harness.tickets.calls == []


async def test_uncertain_worktree_creation_is_found_by_reference_next_time(
    harness: Harness,
) -> None:
    run = harness.discover()
    harness.orca.create_errors.append(OrcaUncertainError("timed out"))

    await harness.launcher.launch_pending()

    assert harness.run(run.id).status is RunStatus.PREPARING

    await harness.launcher.launch_pending()

    assert harness.orca.created == ["LPD-1"]
    assert harness.run(run.id).status is RunStatus.RUNNING


async def test_busy_slots_hold_pending_runs(harness: Harness) -> None:
    first = harness.discover("LPD-1")
    second = harness.discover("LPD-2")

    launched = await harness.launcher.launch_pending()

    assert [run.id for run in launched] == [first.id]
    assert harness.run(second.id).status is RunStatus.DISCOVERED

    harness.finish(first.id)

    await harness.launcher.launch_pending()

    assert harness.run(second.id).status is RunStatus.RUNNING


async def test_a_stalled_agent_keeps_its_slot(harness: Harness) -> None:
    run = harness.discover("LPD-1")
    other = harness.discover("LPD-2")

    await harness.launcher.launch_pending()
    harness.runs.mark_waiting(run.id, WaitingReason.AGENT_STALLED, "no output")
    await harness.launcher.launch_pending()

    assert harness.run(other.id).status is RunStatus.DISCOVERED


async def test_a_ticket_blocked_by_an_open_ticket_waits_without_a_worktree(
    harness: Harness,
) -> None:
    run = harness.discover("LPD-1")
    blocker = {
        "type": {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"},
        "inwardIssue": {
            "key": "LPD-2",
            "fields": {"status": {"name": "Open", "statusCategory": {"key": "new"}}},
        },
    }
    harness.tickets.links["LPD-1"] = [blocker]

    await harness.launcher.launch_pending()

    assert harness.orca.created == []
    assert harness.run(run.id).status is RunStatus.PREPARING
    assert harness.run(run.id).waiting_reason is WaitingReason.BLOCKED_BY_TICKETS
    assert "LPD-2 (Open)" in (harness.run(run.id).error_message or "")

    blocker["inwardIssue"]["fields"]["status"] = {
        "name": "Closed",
        "statusCategory": {"key": "done"},
    }

    await harness.launcher.launch_pending()

    assert harness.orca.created == ["LPD-1"]
    assert harness.run(run.id).status is RunStatus.RUNNING


async def test_run_whose_workflow_was_removed_fails(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    run = harness.discover()
    harness.launcher._resolver = WorkflowResolver(settings(tmp_path, projects={}))

    await harness.launcher.launch_pending()

    assert harness.run(run.id).status is RunStatus.FAILED
    assert "no longer configured" in (harness.run(run.id).error_message or "")


def test_harness_uses_a_real_database(harness: Harness) -> None:
    assert isinstance(harness.connection, sqlite3.Connection)


def test_worktree_name_is_the_key_and_the_title_as_a_slug() -> None:
    assert worktree_name("LPD-1234", "Completar task") == "LPD-1234-completar-task"
    assert worktree_name("LPD-1", "Corrección: ¿por qué falla el/la import?") == (
        "LPD-1-correccion-por-que-falla-el-la-import"
    )


def test_long_titles_are_cut_at_a_word() -> None:
    name = worktree_name(
        "LPD-1", "The preview selector offers no CMS entries for a display page template"
    )

    assert name == "LPD-1-the-preview-selector-offers-no-cms-entries-for-a"


def test_title_without_letters_or_digits_leaves_the_key() -> None:
    assert worktree_name("LPD-1", " ¿? ") == "LPD-1"


class FakeWorktreeScript:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.requests: list[WorktreeRequest] = []
        self.errors: list[Exception] = []

    async def __call__(self, script: Path, request: WorktreeRequest, time_limit: float) -> Path:
        self.requests.append(request)

        if self.errors:
            raise self.errors.pop(0)

        path = self.root / "agents" / request.name / "portal"
        (path / ".git").mkdir(parents=True, exist_ok=True)

        return path


def scripted(tmp_path: Path) -> tuple[Harness, FakeWorktreeScript]:
    config = settings(
        tmp_path,
        repositories={
            "portal": {
                "path": str(tmp_path / "portal"),
                "worktree_script": str(tmp_path / "create-worktree"),
            }
        },
    )
    harness = Harness(tmp_path, config)
    worktree_script = FakeWorktreeScript(tmp_path)
    harness.provisioner._worktree_script = worktree_script

    return harness, worktree_script


async def test_worktree_script_creates_the_worktree_instead_of_orca(tmp_path: Path) -> None:
    harness, worktree_script = scripted(tmp_path)
    run = harness.discover()

    await harness.launcher.launch_pending()

    worktree = harness.worktrees.find_current("LPD-1")
    path = tmp_path / "agents" / "LPD-1-summary-of-lpd-1" / "portal"

    assert harness.run(run.id).status is RunStatus.RUNNING
    assert harness.orca.created == []
    assert worktree_script.requests == [
        WorktreeRequest(
            "LPD-1",
            "LPD-1-summary-of-lpd-1",
            "LPD-1",
            "master",
            tmp_path / "portal",
        )
    ]
    assert harness.orca.linked == [str(path)]
    assert harness.orca.display_names == {f"repo::{path}": "LPD-1 Summary of LPD-1"}
    assert worktree is not None and worktree.path == path
    assert (path / "CLAUDE-TASK.md").exists()


async def test_scripted_worktree_waits_until_orca_lists_it(tmp_path: Path) -> None:
    harness, worktree_script = scripted(tmp_path)
    run = harness.discover()
    harness.orca.link_errors.append(OrcaCommandError("selector_not_found", "no such worktree"))

    await harness.launcher.launch_pending()

    assert harness.run(run.id).status is RunStatus.PREPARING

    await harness.launcher.launch_pending()

    assert harness.run(run.id).status is RunStatus.RUNNING
    assert len(worktree_script.requests) == 2


async def test_failed_worktree_script_fails_the_run(tmp_path: Path) -> None:
    harness, worktree_script = scripted(tmp_path)
    run = harness.discover()
    worktree_script.errors.append(WorktreeScriptError("worktree script exited with 1: nope"))

    await harness.launcher.launch_pending()

    assert harness.run(run.id).status is RunStatus.FAILED
    assert harness.run(run.id).error_message == "worktree script exited with 1: nope"
    assert harness.orca.linked == []


async def test_worktree_script_that_asks_to_try_again_keeps_the_run(tmp_path: Path) -> None:
    harness, worktree_script = scripted(tmp_path)
    run = harness.discover()
    worktree_script.errors.extend(
        WorktreeScriptTryAgainError("asked to try again: locked") for _ in range(3)
    )

    # Each cycle of the same wait: only the first one is an event.

    for _ in range(3):
        await harness.launcher.launch_pending()

    waiting = harness.run(run.id)
    statuses = [event.detail for event in harness.runs.events(run.id) if event.kind == "status"]

    assert statuses == ["PREPARING", "PREPARING worktree_script: asked to try again: locked"]

    assert waiting.status is RunStatus.PREPARING
    assert waiting.waiting_reason is WaitingReason.WORKTREE_SCRIPT
    assert waiting.error_message == "asked to try again: locked"
    assert harness.orca.linked == []

    await harness.launcher.launch_pending()

    resumed = harness.run(run.id)

    assert resumed.status is RunStatus.RUNNING
    assert resumed.waiting_reason is None
    assert resumed.error_message is None
    assert len(worktree_script.requests) == 4


async def test_reopened_ticket_asks_the_script_for_its_kept_branch(tmp_path: Path) -> None:
    harness, worktree_script = scripted(tmp_path)
    harness.discover()
    await harness.launcher.launch_pending()
    worktree = harness.worktrees.find_current("LPD-1")

    assert worktree is not None

    harness.tickets.closed.add("LPD-1")
    await harness.janitor.sweep()
    harness.tickets.closed.clear()
    harness.branches.add(worktree.branch_name)

    harness.discover()
    await harness.launcher.launch_pending()

    reopened = worktree_script.requests[-1]

    assert reopened.branch == worktree.branch_name
    assert reopened.base_branch == worktree.base_branch
    assert harness.git_threads and threading.main_thread() not in harness.git_threads
