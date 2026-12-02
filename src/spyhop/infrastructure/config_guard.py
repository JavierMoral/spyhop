"""The config guard: a PreToolUse hook that refuses each change of a file
that configures the checks of the code, such as the source formatter, the
linters and the Claude settings. An agent must fix the code, not make the
checks less strict. The guard refuses the new files too, because a new
suppressions file also makes the checks less strict.

The guard sees only the file tools. The checks runner also compares the
commits of the fix rounds (see check_weakening), which finds a change that a
shell command made.
"""

from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import Any

from spyhop.infrastructure.fact_gate import GATED_TOOLS

# The names of the files that configure the checks of the code.
CHECK_FILES = (
    "checkstyle*.xml",
    "source-formatter*",
    ".eslintrc*",
    "eslint.config.*",
    ".prettierrc*",
    "prettier.config.*",
)

CLAUDE_SETTINGS = ".claude/settings*.json"

REFUSAL = """Spyhop config guard: {path} configures the checks of the code. Do \
not change it. Change the code so that it passes the checks. If the ticket \
needs a change of this file, say so in your answer and stop."""


def is_check_file(path: str) -> bool:
    pure = PurePosixPath(path)

    return any(fnmatchcase(pure.name, name) for name in CHECK_FILES) or pure.match(CLAUDE_SETTINGS)


def guard(payload: dict[str, Any]) -> str | None:
    """The reason to refuse the tool call of the hook event, or None to let
    it go through."""

    if payload.get("hook_event_name") != "PreToolUse":
        return None

    if payload.get("tool_name") not in GATED_TOOLS:
        return None

    tool_input = payload.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")

    if not target or not is_check_file(target):
        return None

    return REFUSAL.format(path=target)
