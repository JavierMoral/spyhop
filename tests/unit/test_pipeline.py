"""Pipelines: checks phases run by Spyhop before and after the agent steps."""

import fcntl
import json
import os
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from spyhop.application import checkpoint_runner
from spyhop.application.run_commands import RunCommandError, RunCommands
from spyhop.application.work_results import stream_file
from spyhop.application.work_runner import prompt_file
from spyhop.domain.enums import RunStatus, WaitingReason
from spyhop.domain.exceptions import JiraUnavailableError, UnitError
from spyhop.domain.models import AutomationRun, ChecksPhase, StepRun, Worktree
from tests.factories import settings
from tests.fakes import PLAN_APPROVED, PLAN_REVIEW, SPYHOP, Harness, git
from tests.unit.test_checkpoint_planner import checkpoint

BUG = {
    "name": "bug_fix",
    "trigger_statuses": ["In Progress"],
    "repository": "portal",
    "prompt": "bug_fix.md",
    "pipeline": "bug",
}


def harness_with(tmp_path: Path, *pipeline: Any, with_supervisor_session: bool = False) -> Harness:
    config = settings(
        tmp_path,
        projects={"LPD": {"workflows": {"Bug": BUG}}},
        pipelines={"bug": list(pipeline)},
    )
    harness = Harness(tmp_path, config, with_supervisor_session)

    harness.orca.real_git = True

    checkpoint(harness.agents_dir, "ticket-info", mode="read", inputs=["ticket"])
    checkpoint(harness.agents_dir, "regressions")
    checkpoint(harness.agents_dir, "security", mode="read")
    checkpoint(harness.agents_dir, "mutation", after=["regressions"])

    return harness


async def started(harness: Harness) -> tuple[AutomationRun, Worktree]:
    run = harness.discover()

    await harness.launcher.launch_pending()

    worktree = harness.worktrees.find_current("LPD-1")

    assert worktree is not None

    return harness.run(run.id), worktree


def running(harness: Harness, run: AutomationRun) -> list[StepRun]:
    run = harness.run(run.id)
    rows = harness.checkpoint_runs.list_round(
        run.id, run.phase, harness.checkpoint_runs.last_round(run.id, run.phase)
    )

    return [row for row in rows if row.status == "RUNNING"]


def answer(
    harness: Harness,
    run: AutomationRun,
    name: str,
    verdict: str = "PASS",
    findings: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> None:
    """Writes the result file that `spyhop checkpoints exec` would write."""

    [row] = [row for row in running(harness, run) if row.name == name]
    data = {
        "verdict": verdict,
        "head": row.head,
        "commands": [{"command": "./gradlew test", "result": "0"}],
        "findings": findings or [],
        **overrides,
    }

    row.output_file.parent.mkdir(parents=True, exist_ok=True)
    row.output_file.write_text(
        json.dumps({"exit_code": 0, "output": {"is_error": False, "structured_output": data}})
    )


def pending_commands(harness: Harness, run: AutomationRun) -> list[str]:
    return [
        row["kind"]
        for row in harness.connection.execute(
            "SELECT kind FROM run_commands WHERE run_id = ? AND consumed_at IS NULL", (run.id,)
        )
    ]


def written(path: Path, text: str, ahead: float = 0) -> None:
    """Writes the file with the exact current time, plus ``ahead`` seconds, as
    its mtime. Linux sets mtime from a coarse clock, which can be a few
    milliseconds before a time that Spyhop took just before."""

    path.write_text(text)

    mtime = time.time() + ahead

    os.utime(path, (mtime, mtime))


HIGH = [{"severity": "high", "file": "App.java", "line": 1, "summary": "Broken."}]


async def test_checks_before_the_plan_run_without_an_agent_and_then_start_it(
    tmp_path: Path,
) -> None:
    harness = harness_with(
        tmp_path, {"checks": ["ticket-info"]}, "plan", "plan_review", "implement"
    )
    run, worktree = await started(harness)

    assert run.status is RunStatus.RUNNING

    await harness.supervisor.supervise()

    [unit] = harness.units.started
    [row] = running(harness, run)

    assert unit["unit"] == f"spyhop-checkpoint-{run.id}-{row.id}"
    assert unit["command"][:5] == [str(SPYHOP), "steps", "exec", "ticket-info", "--base"]
    assert unit["cwd"] == worktree.path
    assert unit["log"] == row.output_file.with_suffix(".log")
    assert row.unit == unit["unit"]
    assert row.inputs == "ticket=2026-11-01T09:00:00.000+0000"

    answer(harness, run, "ticket-info")
    await harness.supervisor.supervise()

    plan = harness.checkpoint_runs.last_work(run.id)

    assert harness.run(run.id).phase == 1
    assert plan is not None and (plan.name, plan.turn) == ("plan", "launch")
    assert "escribe CLAUDE-PLAN.md" in prompt_file(plan).read_text()
    assert "| ticket-info | PASS | ticket=2026-11-01T09:00:00.000+0000 | 1 |" in (
        (worktree.path / "CLAUDE-CHECKPOINTS.md").read_text()
    )
    assert (
        ", phase 0, round 1: PASS"
        in (worktree.path / "CLAUDE-CHECKPOINT-ticket-info.md").read_text()
    )
    assert git(worktree.path, "status", "--porcelain") == ""


async def test_the_checkpoint_of_a_run_that_ended_ends_before_it_is_stopped(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)

    harness.runs.mark_failed(run.id, "marked as failed by a person")
    await harness.supervisor.supervise()

    still = harness.checkpoint_runs.get(row.id)

    assert still is not None and still.status == "RUNNING"
    assert harness.units.stopped == []

    harness.units.inactive.add(str(row.unit))
    await harness.supervisor.supervise()

    stopped = harness.checkpoint_runs.get(row.id)

    assert stopped is not None and stopped.status == "STOPPED"
    assert harness.units.stopped == []


async def test_checks_wait_for_jira_without_a_person_when_it_does_not_answer(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    harness.tickets.issue_error = JiraUnavailableError("GET /issue failed: ConnectError")
    await harness.supervisor.supervise()

    assert harness.run(run.id).status is RunStatus.RUNNING
    assert harness.units.started == []

    harness.tickets.issue_error = None
    await harness.supervisor.supervise()

    assert len(harness.units.started) == 1


async def test_a_failed_check_waits_and_runs_again_when_the_ticket_changes(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, worktree = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    await harness.supervisor.supervise()

    waiting = harness.run(run.id)

    assert waiting.status is RunStatus.WAITING_FOR_HUMAN
    assert waiting.waiting_reason is WaitingReason.CHECKPOINTS_FAILED
    assert waiting.error_message is not None
    assert waiting.error_message.startswith("checkpoints failed: ticket-info; see ")

    await harness.supervisor.supervise()

    assert len(harness.units.started) == 1

    harness.tickets.updated["LPD-1"] = "2026-11-02T09:00:00.000+0000"
    await harness.supervisor.supervise()

    assert len(harness.units.started) == 2
    assert harness.run(run.id).status is RunStatus.RUNNING
    assert harness.checkpoint_runs.last_round(run.id, 0) == 2


async def test_a_changed_input_does_not_start_a_round_after_the_last_round_of_a_fix_phase(
    tmp_path: Path,
) -> None:
    harness = harness_with(
        tmp_path, "implement", {"checks": ["ticket-info"], "on_fail": "fix", "rounds": 1}
    )
    run, _, _ = await implemented(harness)

    answer(harness, run, "ticket-info", "FAIL", HIGH)
    harness.tickets.updated["LPD-1"] = "2026-11-02T09:00:00.000+0000"
    await harness.supervisor.supervise()
    await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED
    assert harness.checkpoint_runs.last_round(run.id, 1) == 1

    harness.runs.request_checks(run.id)
    await harness.supervisor.supervise()

    assert harness.checkpoint_runs.last_round(run.id, 1) == 2


async def test_a_changed_input_starts_a_round_after_the_last_round_of_a_human_phase(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"], "rounds": 1}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    await harness.supervisor.supervise()
    harness.tickets.updated["LPD-1"] = "2026-11-02T09:00:00.000+0000"
    await harness.supervisor.supervise()

    assert harness.checkpoint_runs.last_round(run.id, 0) == 2


async def test_a_skipped_checkpoint_does_not_run_again_and_its_fail_does_not_count(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info", "security"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    answer(harness, run, "security", "FAIL", HIGH)
    await harness.supervisor.supervise()
    harness.runs.skip_checkpoint(run.id, "ticket-info")
    harness.runs.request_checks(run.id)
    await harness.supervisor.supervise()

    assert [row.name for row in running(harness, run)] == ["security"]
    assert [row.name for row in harness.checkpoint_runs.list_round(run.id, 0, 2)] == ["security"]

    answer(harness, run, "security", "FAIL", HIGH)
    await harness.supervisor.supervise()

    waiting = harness.run(run.id)

    assert waiting.error_message is not None
    assert "failed: security;" in waiting.error_message

    harness.runs.skip_checkpoint(run.id, "security")
    await harness.supervisor.supervise()

    assert harness.run(run.id).phase == 1


async def test_rerun_on_request_without_a_change_of_inputs(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    await harness.supervisor.supervise()
    harness.runs.request_checks(run.id)

    assert pending_commands(harness, run) == ["checks"]

    await harness.supervisor.supervise()

    assert harness.checkpoint_runs.last_round(run.id, 0) == 2
    assert pending_commands(harness, run) == []


async def test_rerun_of_the_failed_checkpoints_keeps_each_pass_with_the_same_inputs(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info", "security"]}, "implement")
    run, worktree = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    answer(harness, run, "security")
    await harness.supervisor.supervise()
    harness.runs.request_checks(run.id, failed_only=True)
    await harness.supervisor.supervise()

    assert [row.name for row in running(harness, run)] == ["ticket-info"]

    [kept] = [
        row for row in harness.checkpoint_runs.list_round(run.id, 0, 2) if row.name == "security"
    ]

    assert kept.verdict == "PASS"
    assert kept.detail == "kept from round 1"

    answer(harness, run, "ticket-info")
    await harness.supervisor.supervise()

    assert harness.run(run.id).phase == 1
    assert len(harness.units.started) == 4  # three checkpoints and the implement turn
    assert "| security | PASS | " in (worktree.path / "CLAUDE-CHECKPOINTS.md").read_text()


async def test_rerun_of_the_failed_checkpoints_runs_a_pass_with_changed_inputs(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info", "security"]}, "implement")
    run, worktree = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    answer(harness, run, "security")
    await harness.supervisor.supervise()
    git(worktree.path, "commit", "--quiet", "--allow-empty", "-m", "LPD-1 Change")
    harness.runs.request_checks(run.id, failed_only=True)
    await harness.supervisor.supervise()

    assert sorted(row.name for row in running(harness, run)) == ["security", "ticket-info"]


def end_turn(harness: Harness, run: AutomationRun) -> StepRun:
    """Writes the done result of the last turn of the run, as `spyhop steps
    exec --kind work` would."""

    row = harness.checkpoint_runs.last_work(run.id)

    assert row is not None

    ran(row, TEST)
    row.output_file.write_text(
        json.dumps(
            {
                "exit_code": 0,
                "output": {
                    "is_error": False,
                    "structured_output": {
                        "status": "done",
                        "tests": [{"command": TEST, "result": "0"}],
                    },
                },
            }
        )
    )

    return row


TEST = "./gradlew test"


def ran(row: StepRun, *commands: str) -> None:
    """Writes the stream of the turn with a Bash call for each command."""

    calls = [{"type": "tool_use", "name": "Bash", "input": {"command": c}} for c in commands]
    event = {"type": "assistant", "message": {"content": calls}}

    stream_file(row.output_file).parent.mkdir(parents=True, exist_ok=True)
    stream_file(row.output_file).write_text(json.dumps(event) + "\n")


async def implemented(harness: Harness) -> tuple[AutomationRun, Worktree, StepRun]:
    """The implementation turn ended done; the checks start."""

    run, worktree = await started(harness)

    git(worktree.path, "checkout", "--quiet", "-b", "LPD-1")
    (worktree.path / "App.java").write_text("class App { int fixed; }\n")
    git(worktree.path, "commit", "--quiet", "-am", "LPD-1 Fix")
    written(worktree.path / "CLAUDE-RESULT.md", "done", ahead=1)

    row = end_turn(harness, run)

    await harness.supervisor.supervise()

    return harness.run(run.id), worktree, row


async def test_checks_after_the_implementation_run_in_stages_and_complete_the_run(
    tmp_path: Path,
) -> None:
    harness = harness_with(
        tmp_path, "implement", {"checks": ["regressions", "security", "mutation"], "on_fail": "fix"}
    )
    run, worktree, _ = await implemented(harness)

    assert run.status is RunStatus.RUNNING
    assert run.phase == 1
    assert [row.name for row in running(harness, run)] == ["security"]

    answer(harness, run, "security")
    await harness.supervisor.supervise()

    assert [row.name for row in running(harness, run)] == ["regressions"]

    answer(harness, run, "regressions")
    await harness.supervisor.supervise()
    answer(harness, run, "mutation")
    await harness.supervisor.supervise()

    completed = harness.run(run.id)
    table = (worktree.path / "CLAUDE-CHECKPOINTS.md").read_text()

    assert completed.status is RunStatus.COMPLETED
    assert table.index("| regressions | PASS") < table.index("| security | PASS")
    assert table.index("| security | PASS") < table.index("| mutation | PASS")


async def test_a_run_in_progress_keeps_its_pipeline_when_the_configuration_changes(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, "implement", {"checks": ["regressions"], "on_fail": "fix"})
    run, _, _ = await implemented(harness)

    # A checks phase before implement moves implement to index 1.

    harness.config.pipelines["bug"] = settings(
        tmp_path,
        pipelines={"bug": [{"checks": ["ticket-info"]}, "implement", {"checks": ["regressions"]}]},
    ).pipelines["bug"]

    answer(harness, run, "regressions")
    await harness.supervisor.supervise()

    assert harness.run(run.id).status is RunStatus.COMPLETED


async def test_a_run_from_before_the_stored_pipeline_gets_it_on_supervision(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, "implement", {"checks": ["regressions"], "on_fail": "fix"})
    run, _, _ = await implemented(harness)

    harness.connection.execute("UPDATE automation_runs SET pipeline = NULL")

    await harness.supervisor.supervise()

    assert harness.run(run.id).pipeline == ("implement", ChecksPhase(("regressions",), "fix"))


async def test_the_last_round_does_not_fix(tmp_path: Path) -> None:
    harness = harness_with(
        tmp_path, "implement", {"checks": ["regressions"], "on_fail": "fix", "rounds": 1}
    )
    run, _, _ = await implemented(harness)

    answer(harness, run, "regressions", "FAIL", HIGH)
    await harness.supervisor.supervise()

    waiting = harness.run(run.id)

    assert harness.orca.prompts == []
    assert waiting.waiting_reason is WaitingReason.CHECKPOINTS_FAILED
    assert waiting.error_message is not None
    assert "after 1 rounds" in waiting.error_message


@pytest.mark.parametrize(
    ("overrides", "validation"),
    [
        ({"head": "0" * 40}, "is not the HEAD of the stage"),
        ({"commands": []}, "a PASS needs commands as evidence"),
        (
            {"findings": [{"severity": "medium", "summary": "Risk."}]},
            "a PASS cannot have a high or medium finding",
        ),
        ({"outcome": "blocked"}, "outcome blocked does not go with verdict PASS"),
        ({"outcome": "unknown"}, "outcome 'unknown' is not one of"),
    ],
)
async def test_a_result_that_breaks_the_contract_is_a_fail(
    tmp_path: Path, overrides: dict[str, Any], validation: str
) -> None:
    harness = harness_with(tmp_path, "implement", {"checks": ["regressions"]})
    run, worktree, _ = await implemented(harness)
    [row] = running(harness, run)

    answer(harness, run, "regressions", **overrides)
    await harness.supervisor.supervise()

    finished = harness.checkpoint_runs.get(row.id)

    assert finished is not None and finished.verdict == "FAIL"
    assert finished.detail is not None and validation in finished.detail
    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED


async def test_a_blocked_checkpoint_waits_for_a_person_in_a_fix_phase(tmp_path: Path) -> None:
    harness = harness_with(
        tmp_path, "implement", {"checks": ["regressions"], "on_fail": "fix", "rounds": 3}
    )
    run, worktree, _ = await implemented(harness)

    answer(harness, run, "regressions", "FAIL", [{**HIGH[0], "proof": 4}], outcome="blocked")
    await harness.supervisor.supervise()

    waiting = harness.run(run.id)
    report = (worktree.path / "CLAUDE-CHECKPOINT-regressions.md").read_text()

    assert harness.orca.prompts == []
    assert waiting.waiting_reason is WaitingReason.CHECKPOINTS_FAILED
    assert waiting.error_message is not None
    assert "blocked by the environment: regressions" in waiting.error_message
    assert "- Outcome: blocked." in report


async def test_a_fail_without_proof_for_its_findings_is_a_pass(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, "implement", {"checks": ["regressions"], "on_fail": "fix"})
    run, worktree, _ = await implemented(harness)
    [row] = running(harness, run)

    answer(harness, run, "regressions", "FAIL", [{**HIGH[0], "proof": 1}])
    await harness.supervisor.supervise()

    finished = harness.checkpoint_runs.get(row.id)
    report = (worktree.path / "CLAUDE-CHECKPOINT-regressions.md").read_text()

    assert finished is not None and finished.verdict == "PASS"
    assert harness.run(run.id).status is RunStatus.COMPLETED
    assert "**low** (proof 1, given as high)" in report
    assert "The agent gave FAIL" in report


def git_threads(monkeypatch: pytest.MonkeyPatch) -> list[threading.Thread]:
    """The threads in which the checkpoint runner asks Git."""

    threads: list[threading.Thread] = []

    for name in ("has_changes", "head"):
        real = getattr(checkpoint_runner, name)

        def recorded(path: Path, real: Any = real) -> Any:
            threads.append(threading.current_thread())

            return real(path)

        monkeypatch.setattr(checkpoint_runner, name, recorded)

    return threads


async def test_an_exclusive_check_that_leaves_changes_fails_and_blocks_the_next_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = harness_with(tmp_path, "implement", {"checks": ["regressions", "mutation"]})
    run, worktree, _ = await implemented(harness)
    [row] = running(harness, run)
    threads = git_threads(monkeypatch)

    (worktree.path / "App.java").write_text("class App {}\n")
    answer(harness, run, "regressions")
    await harness.supervisor.supervise()

    finished = harness.checkpoint_runs.get(row.id)

    assert finished is not None and finished.verdict == "FAIL"
    assert finished.detail == (
        "the checkpoint left uncommitted changes in the worktree:  M App.java"
    )
    assert threads and threading.main_thread() not in threads


async def test_an_exclusive_check_stopped_before_its_end_does_not_start_on_its_changes(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, "implement", {"checks": ["regressions", "mutation"]})
    run, worktree, _ = await implemented(harness)
    [row] = running(harness, run)

    # A restart of the machine stops the checkpoint after it changed a file.

    (worktree.path / "App.java").write_text("class App {}\n")
    harness.connection.execute("UPDATE step_runs SET boot_id = 'earlier'")
    harness.units.inactive.add(str(row.unit))
    await harness.supervisor.supervise()

    finished = harness.checkpoint_runs.get(row.id)

    assert finished is not None and finished.verdict == "FAIL"
    assert finished.detail == (
        "the checkpoint left uncommitted changes in the worktree:  M App.java"
    )
    assert len([unit for unit in harness.units.started if unit["unit"] == row.unit]) == 1


async def test_a_dirty_worktree_blocks_the_start_of_a_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, worktree = await started(harness)
    threads = git_threads(monkeypatch)

    (worktree.path / "Notes.java").write_text("class Notes {}\n")
    await harness.supervisor.supervise()

    waiting = harness.run(run.id)

    assert harness.units.started == []
    assert waiting.waiting_reason is WaitingReason.UNKNOWN_STATE
    assert waiting.error_message is not None
    assert "checkpoints need a clean worktree" in waiting.error_message
    assert threads and threading.main_thread() not in threads


async def test_a_checkpoint_whose_unit_did_not_start_starts_again(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    # Spyhop stopped after it stored the row and before it started the
    # unit, for longer than the timeout.

    running(harness, run)
    late = harness.clock.advance(timedelta(hours=4))
    harness.connection.execute("UPDATE step_runs SET unit = NULL")
    await harness.supervisor.supervise()
    after = harness.clock()

    first, second = harness.units.started
    [restarted] = running(harness, run)

    assert first == second
    assert late <= restarted.started_at <= after

    # The timeout counts from the start of the unit.

    await harness.supervisor.supervise()

    assert harness.units.stopped == []
    assert len(running(harness, run)) == 1


async def test_a_checkpoint_whose_unit_stopped_in_an_earlier_boot_starts_again(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)
    harness.connection.execute("UPDATE step_runs SET boot_id = 'earlier'")
    harness.units.inactive.add(str(row.unit))
    await harness.supervisor.supervise()

    first, second = harness.units.started
    [restarted] = running(harness, run)

    assert first == second
    assert restarted.id == row.id and restarted.boot_id != "earlier"


async def test_a_checkpoint_without_a_boot_whose_unit_stopped_is_a_fail(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)
    harness.connection.execute("UPDATE step_runs SET boot_id = NULL")
    harness.units.inactive.add(str(row.unit))
    await harness.supervisor.supervise()

    assert len(harness.units.started) == 1
    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED


async def test_a_check_without_a_result_in_time_is_a_fail_after_its_unit_stops(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)
    harness.clock.advance(timedelta(hours=4))
    await harness.supervisor.supervise()

    assert harness.units.stopped == [row.unit]
    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED


async def test_a_check_whose_log_does_not_change_is_a_fail_after_its_unit_stops(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)
    log = row.output_file.with_suffix(".log")
    stall = timedelta(minutes=harness.config.agents.stall_minutes)

    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("> Bash: {}\n")
    await harness.supervisor.supervise()
    harness.clock.advance(stall)
    log.write_text("> Bash: {}\n> Read: {}\n")
    await harness.supervisor.supervise()
    harness.clock.advance(stall - timedelta(minutes=1))
    await harness.supervisor.supervise()

    assert harness.units.stopped == []

    harness.clock.advance(timedelta(minutes=2))
    await harness.supervisor.supervise()

    assert harness.units.stopped == [row.unit]
    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED
    assert "log did not change" in str(harness.checkpoint_runs.get(row.id))


async def test_a_late_check_whose_process_still_runs_blocks_the_phase(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)
    harness.clock.advance(timedelta(hours=4))
    lock_file = row.output_file.parent / f"{row.output_file.name}.lock"

    lock_file.parent.mkdir(parents=True, exist_ok=True)

    with lock_file.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        await harness.supervisor.supervise()

    waiting = harness.run(run.id)

    assert waiting.waiting_reason is WaitingReason.UNKNOWN_STATE
    assert waiting.error_message is not None
    assert "its process still runs" in waiting.error_message
    assert len(running(harness, run)) == 1

    await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED


async def test_a_late_check_whose_process_still_runs_keeps_its_slot(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    [row] = running(harness, run)
    harness.clock.advance(timedelta(hours=4))
    lock_file = row.output_file.parent / f"{row.output_file.name}.lock"

    lock_file.parent.mkdir(parents=True, exist_ok=True)

    with lock_file.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.UNKNOWN_STATE

    other = harness.discover("LPD-2")

    await harness.launcher.launch_pending()

    assert harness.run(other.id).status is not RunStatus.RUNNING

    await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED


async def test_a_checkpoint_whose_unit_did_not_start_gets_no_second_row(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info", "security"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()

    # Spyhop stopped before the unit of ticket-info, the second of the read
    # stage, started.

    harness.connection.execute("UPDATE step_runs SET unit = NULL WHERE name = 'ticket-info'")
    await harness.supervisor.supervise()
    answer(harness, run, "security")
    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info")
    await harness.supervisor.supervise()

    rows = harness.checkpoint_runs.list_round(run.id, 0, 1)

    assert sorted(row.name for row in rows) == ["security", "ticket-info"]
    assert harness.run(run.id).phase == 1


async def test_a_unit_that_does_not_start_gets_a_report(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, worktree = await started(harness)
    harness.units.start_errors.append(UnitError("systemd-run x: no user bus"))

    await harness.supervisor.supervise()

    assert "Validation: the checkpoint did not start: systemd-run x: no user bus." in (
        (worktree.path / "CLAUDE-CHECKPOINT-ticket-info.md").read_text()
    )
    assert "| ticket-info | FAIL |" in (worktree.path / "CLAUDE-CHECKPOINTS.md").read_text()

    await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED


async def test_a_worktree_without_the_report_exclusions_gets_them(tmp_path: Path) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info", "regressions"]}, "implement")
    run, worktree = await started(harness)

    (worktree.path / ".git" / "info" / "exclude").write_text("/CLAUDE-TASK.md\n/.claude/\n")
    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info")
    await harness.supervisor.supervise()

    assert [row.name for row in running(harness, run)] == ["regressions"]


async def test_a_person_accepts_the_failed_checks_and_the_next_phase_starts(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)
    commands = RunCommands(
        harness.runs, harness.worktrees, lambda: harness.orca, PLAN_REVIEW, PLAN_APPROVED
    )

    with pytest.raises(RunCommandError, match="no failed checkpoints that wait for you"):
        commands.accept("LPD-1")

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    await harness.supervisor.supervise()
    await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED

    commands.accept("LPD-1")
    await harness.supervisor.supervise()

    turn = harness.checkpoint_runs.last_work(run.id)

    assert harness.run(run.id).phase == 1
    assert harness.run(run.id).status is RunStatus.RUNNING
    assert turn is not None and (turn.name, turn.turn) == ("implement", "launch")
    assert pending_commands(harness, run) == []


async def test_a_changed_input_does_not_start_a_round_while_the_slots_are_busy(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    await harness.supervisor.supervise()

    other = harness.discover("LPD-2")

    await harness.launcher.launch_pending()

    assert harness.run(other.id).status is RunStatus.RUNNING

    harness.tickets.updated["LPD-1"] = "2026-11-02T09:00:00.000+0000"
    await harness.supervisor.supervise()

    assert harness.run(run.id).status is RunStatus.WAITING_FOR_HUMAN
    assert harness.checkpoint_runs.last_round(run.id, 0) == 1

    harness.finish(other.id)
    await harness.supervisor.supervise()

    assert harness.run(run.id).status is RunStatus.RUNNING
    assert harness.checkpoint_runs.last_round(run.id, 0) == 2


async def test_a_wait_for_a_person_frees_the_slot_and_the_answer_waits_for_one(
    tmp_path: Path,
) -> None:
    harness = harness_with(tmp_path, {"checks": ["ticket-info"]}, "implement")
    run, _ = await started(harness)
    commands = RunCommands(
        harness.runs, harness.worktrees, lambda: harness.orca, PLAN_REVIEW, PLAN_APPROVED
    )

    await harness.supervisor.supervise()
    answer(harness, run, "ticket-info", "FAIL", HIGH)
    await harness.supervisor.supervise()
    await harness.supervisor.supervise()

    assert harness.run(run.id).waiting_reason is WaitingReason.CHECKPOINTS_FAILED

    other = harness.discover("LPD-2")

    await harness.launcher.launch_pending()

    assert harness.run(other.id).status is RunStatus.RUNNING

    commands.accept("LPD-1")
    await harness.supervisor.supervise()

    assert harness.run(run.id).status is RunStatus.WAITING_FOR_HUMAN
    assert harness.run(run.id).phase == 0
    assert pending_commands(harness, run) == ["accept"]

    harness.finish(other.id)
    await harness.supervisor.supervise()

    assert harness.run(run.id).status is RunStatus.RUNNING
    assert harness.run(run.id).phase == 1


async def test_the_session_hears_the_round_that_a_fix_turn_fixes(tmp_path: Path) -> None:
    harness = harness_with(
        tmp_path,
        "implement",
        {"checks": ["regressions"], "on_fail": "fix"},
        with_supervisor_session=True,
    )
    run, _, _ = await implemented(harness)

    answer(harness, run, "regressions", "FAIL", HIGH)
    await harness.supervisor.supervise()

    told = [session["command"] for session in harness.orca.terminals] + [
        text for _, text in harness.orca.prompts
    ]

    assert any("turno fix de implement, tras la ronda 1 arrancado" in text for text in told)
