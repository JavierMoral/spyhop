"""The progress of a headless turn that runs, from its log.

`spyhop steps exec` writes one line `> <Tool>: <input>` for each tool call of
the agent, and the text of the agent as it is. A summary reads only the part
of the log after ``offset``, so each summary tells what is new since the one
before it.
"""

from dataclasses import dataclass
from pathlib import Path

TOOL_PREFIX = "> "

LINE_LIMIT = 160


@dataclass(frozen=True)
class Progress:
    calls: int  # the tool calls since the offset
    last_call: str | None  # the last tool call, shortened
    last_text: str | None  # the last line of text of the agent, shortened
    offset: int  # where the next summary starts


def read_progress(log: Path, offset: int) -> Progress:
    try:
        with log.open("rb") as file:
            file.seek(offset)
            data = file.read()
    except OSError:
        return Progress(0, None, None, offset)

    # A line that the unit still writes is read by the next summary.

    end = data.rfind(b"\n") + 1
    lines = data[:end].decode(errors="replace").splitlines()
    calls = [line for line in lines if line.startswith(TOOL_PREFIX)]
    texts = [line for line in lines if line.strip() and not line.startswith(TOOL_PREFIX)]

    return Progress(
        len(calls),
        _short(calls[-1].removeprefix(TOOL_PREFIX)) if calls else None,
        _short(texts[-1]) if texts else None,
        offset + end,
    )


def _short(line: str) -> str:
    line = line.strip()

    return line if len(line) <= LINE_LIMIT else line[: LINE_LIMIT - 1] + "…"


# The end of the log that repeated_call reads: enough for many calls.
TAIL_BYTES = 64 * 1024


def repeated_call(log: Path) -> tuple[int, str | None]:
    """How many times the last tool call of the log comes one after the
    other at its end, and that call, shortened."""

    try:
        with log.open("rb") as file:
            file.seek(max(0, file.seek(0, 2) - TAIL_BYTES))
            data = file.read()
    except OSError:
        return 0, None

    end = data.rfind(b"\n") + 1
    calls = [
        line
        for line in data[:end].decode(errors="replace").splitlines()
        if line.startswith(TOOL_PREFIX)
    ]

    if not calls:
        return 0, None

    count = 0

    for call in reversed(calls):
        if call != calls[-1]:
            break

        count += 1

    return count, _short(calls[-1].removeprefix(TOOL_PREFIX))
