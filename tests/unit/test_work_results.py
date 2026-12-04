"""The outcome of a turn of an agent, from its result file."""

import json
from pathlib import Path
from typing import Any

import pytest

from spyhop.application.work_results import WorkResult, unrun_tests, validate_work


def payload(**output: Any) -> dict[str, Any]:
    return {"exit_code": 0, "output": {"is_error": False, **output}}


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            payload(structured_output={"status": "done", "summary": "Two commits"}),
            WorkResult("done", None, None, "Two commits"),
        ),
        (
            payload(
                structured_output={
                    "status": "question",
                    "question": "Keep the deprecated method?",
                    "summary": "Stopped before the API change",
                }
            ),
            WorkResult(
                "question", None, "Keep the deprecated method?", "Stopped before the API change"
            ),
        ),
        # The object as text, when the agent did not give a structured output.
        (
            payload(result='Done.\n```json\n{"status": "done", "summary": "ok"}\n```'),
            WorkResult("done", None, None, "ok"),
        ),
        (
            payload(structured_output={"status": "question", "summary": "?"}),
            WorkResult("lost", "the result has status question and no question"),
        ),
        (
            payload(structured_output={"verdict": "PASS"}),
            WorkResult("lost", "the result has no status done or question"),
        ),
        (
            {"exit_code": 137, "output": None},
            WorkResult("lost", "claude exited with 137 without a result"),
        ),
        (None, WorkResult("lost", "the result file is not valid JSON")),
        (
            payload(is_error=True, subtype="error_max_turns", num_turns=40),
            WorkResult("lost", "claude ended with an error: error_max_turns"),
        ),
        # `--resume` of a session that does not exist.
        (
            payload(is_error=True, subtype="error_during_execution", num_turns=0),
            WorkResult("resume_failed", "claude ended with error_during_execution"),
        ),
    ],
)
def test_the_outcome_of_a_turn(given: dict[str, Any] | None, expected: WorkResult) -> None:
    assert validate_work(given) == expected


def test_a_done_turn_gives_its_test_commands() -> None:
    given = payload(
        structured_output={
            "status": "done",
            "summary": "ok",
            "tests": [{"command": "./gradlew test", "result": "0"}, {"command": " ", "result": ""}],
        }
    )

    assert validate_work(given).tests == ("./gradlew test",)


def test_a_test_command_counts_as_run_inside_a_longer_bash_call(tmp_path: Path) -> None:
    stream = tmp_path / "row.stream.jsonl"
    call = {"type": "tool_use", "name": "Bash", "input": {"command": "cd a &&  ./gradlew\n test"}}
    read = {"type": "tool_use", "name": "Read", "input": {"command": "./gradlew check"}}
    stream.write_text(
        "not json\n" + json.dumps({"type": "assistant", "message": {"content": [call, read]}})
    )

    assert unrun_tests(("./gradlew test", "./gradlew check"), stream) == ["./gradlew check"]
    assert unrun_tests(("./gradlew test",), tmp_path / "missing.jsonl") == ["./gradlew test"]


def test_a_test_command_counts_as_run_without_its_leading_cd(tmp_path: Path) -> None:
    stream = tmp_path / "row.stream.jsonl"
    call = {
        "type": "tool_use",
        "name": "Bash",
        "input": {"command": "for m in a b; do (cd $m && ../../gradlew formatSource); done"},
    }
    stream.write_text(json.dumps({"type": "assistant", "message": {"content": [call]}}))

    assert unrun_tests(("cd x/a && ../../gradlew formatSource",), stream) == []
    assert unrun_tests(("cd x/a && ../../gradlew check",), stream) == [
        "cd x/a && ../../gradlew check"
    ]


def test_a_test_command_counts_as_run_without_a_final_note(tmp_path: Path) -> None:
    stream = tmp_path / "row.stream.jsonl"
    call = {
        "type": "tool_use",
        "name": "Bash",
        "input": {"command": "cd a && ./gradlew test | tail"},
    }
    stream.write_text(json.dumps({"type": "assistant", "message": {"content": [call]}}))

    assert unrun_tests(("cd a && ./gradlew test (before the fix)",), stream) == []
    assert unrun_tests(("./gradlew test (a) (b)",), stream) == ["./gradlew test (a) (b)"]
    assert unrun_tests(("./gradlew check && (cd b && ./gradlew test)",), stream) == [
        "./gradlew check && (cd b && ./gradlew test)"
    ]
