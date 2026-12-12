"""The result of a turn of an agent of the run (a work row).

A turn ends with a JSON object of WORK_SCHEMA in the result event of
`claude -p`. The agent cannot wait for an answer in that mode, so a turn
that needs a decision ends with ``status: question``.

A done turn gives in ``tests`` the test commands that it ran. Spyhop
compares them with the Bash calls in the stream of the turn, which
`spyhop steps exec` writes next to the result file.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from spyhop.application.checkpoint_reports import structured_data

WORK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "question"]},
        "question": {
            "type": "string",
            "description": "Required with status question: the question for a person.",
        },
        "summary": {"type": "string"},
        "tests": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["command", "result"],
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The exact text of the Bash call, without notes.",
                    },
                    "result": {"type": "string"},
                },
            },
        },
    },
    "required": ["status", "summary"],
}


@dataclass(frozen=True)
class WorkResult:
    """``done`` and ``question``: what the agent gave. ``lost``: no valid
    result, see ``detail``. ``resume_failed``: `--resume` found no session,
    so the turn did not start."""

    outcome: Literal["done", "question", "lost", "resume_failed"]
    detail: str | None = None
    question: str | None = None
    summary: str | None = None
    tests: tuple[str, ...] = field(default=())


def stream_file(output_file: Path) -> Path:
    """The stream of `claude -p` of the turn whose result is ``output_file``."""

    return output_file.with_suffix(".stream.jsonl")


def tool_uses(stream: Path) -> list[dict[str, Any]]:
    """The tool calls in a stream of `claude -p --output-format stream-json`,
    also the calls of its subagents."""

    calls = []

    try:
        lines = stream.read_text().splitlines()
    except OSError:
        return []

    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue

        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue

        for content in (event.get("message") or {}).get("content") or []:
            if isinstance(content, dict) and content.get("type") == "tool_use":
                calls.append(content)

    return calls


def unrun_tests(tests: tuple[str, ...], *streams: Path) -> list[str]:
    """The commands of ``tests`` that no Bash call in ``streams`` contains.

    A leading ``cd <dir> &&`` does not count: the agent can run the same
    command in a loop over directories or from another working directory.
    A note in parentheses at the end of a command does not count either."""

    commands = [
        _words(str((call.get("input") or {}).get("command") or ""))
        for stream in streams
        for call in tool_uses(stream)
        if call.get("name") == "Bash"
    ]

    return [test for test in tests if not any(_without_cd(test) in command for command in commands)]


def _words(command: str) -> str:
    return " ".join(command.split())


def _without_cd(command: str) -> str:
    parts = [part.strip() for part in re.sub(r"\s+\([^()&;|]*\)$", "", _words(command)).split("&&")]

    while len(parts) > 1 and parts[0].startswith("cd "):
        parts.pop(0)

    return " && ".join(parts)


def validate_work(payload: dict[str, Any] | None) -> WorkResult:
    """The outcome of a turn, from the payload that `spyhop steps exec`
    writes: the exit code of claude and its last result event."""

    if payload is None:
        return WorkResult("lost", "the result file is not valid JSON")

    output = payload.get("output")

    if not isinstance(output, dict):
        return WorkResult("lost", f"claude exited with {payload.get('exit_code')} without a result")

    if output.get("is_error"):
        # Without a session, `--resume` stops before the first turn.

        if output.get("num_turns") == 0:
            return WorkResult("resume_failed", f"claude ended with {output.get('subtype')}")

        return WorkResult("lost", f"claude ended with an error: {output.get('subtype')}")

    data = structured_data(output)

    if not isinstance(data, dict) or data.get("status") not in ("done", "question"):
        return WorkResult("lost", "the result has no status done or question")

    summary = data.get("summary") if isinstance(data.get("summary"), str) else None

    if data["status"] == "question":
        question = data.get("question")

        if not isinstance(question, str) or not question.strip():
            return WorkResult("lost", "the result has status question and no question")

        return WorkResult("question", None, question, summary)

    tests = tuple(
        test["command"]
        for test in data.get("tests") or []
        if isinstance(test, dict)
        and isinstance(test.get("command"), str)
        and test["command"].strip()
    )

    return WorkResult("done", None, None, summary, tests)
