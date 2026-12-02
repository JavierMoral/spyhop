"""The fact gate: a PreToolUse hook that refuses the first change of each
existing file in a Claude session, and tells the agent the facts to give
before it changes the file again. The facts make the agent read the callers
and the tests before it edits. The second attempt goes through.

Only the files in the worktree that exist before the change are gated. A new
file and a CLAUDE-*.md file are not, so the plan and the result of an agent
are not gated. The gated files of each session are in one text file, with
one path for each line.
"""

import re
from pathlib import Path
from typing import Any

# The directory of the session files, in the state directory of Spyhop.
GATE_STATES = "gate"

GATED_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

FACTS = """Spyhop fact gate: before you change {path}, give these facts in your \
answer. Then make the same change again.

1. The files that import or call {path}. Find them with Grep. Do not guess.
2. The public classes and methods that the change affects, and their callers.
3. The tests that cover this code, and the test that will show the change.
4. The step of CLAUDE-PLAN.md that this change implements, as a quotation."""


def gate(states_dir: Path, payload: dict[str, Any]) -> str | None:
    """The reason to refuse the tool call of the hook event, or None to let
    it go through. A refusal records the file, so the next attempt goes
    through."""

    if payload.get("hook_event_name") != "PreToolUse":
        return None

    if payload.get("tool_name") not in GATED_TOOLS:
        return None

    tool_input = payload.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    session = payload.get("session_id")
    cwd = payload.get("cwd")

    if not target or not session or not cwd:
        return None

    root = Path(cwd).resolve()
    path = (root / target).resolve()

    if not path.is_relative_to(root) or not path.is_file() or path.name.startswith("CLAUDE-"):
        return None

    relative = str(path.relative_to(root))
    states_dir.mkdir(parents=True, exist_ok=True)
    state = states_dir / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', session)}.txt"
    gated = state.read_text().splitlines() if state.is_file() else []

    if relative in gated:
        return None

    with state.open("a") as file:
        file.write(relative + "\n")

    return FACTS.format(path=relative)
