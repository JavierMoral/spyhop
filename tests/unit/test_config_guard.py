"""The config guard: no change of a file that configures the checks."""

from typing import Any

from spyhop.infrastructure.config_guard import guard


def event(target: str, tool: str = "Edit") -> dict[str, Any]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": target},
        "session_id": "s1",
        "cwd": "/worktree",
    }


def test_a_change_of_a_check_file_is_refused() -> None:
    for target in (
        "modules/apps/foo/source-formatter-suppressions.xml",
        "/worktree/portal-impl/source-formatter.properties",
        "checkstyle-jsp.xml",
        "modules/.eslintrc.js",
        "modules/eslint.config.mjs",
        "modules/.prettierrc.js",
        "/worktree/.claude/settings.local.json",
    ):
        reason = guard(event(target, tool="Write"))

        assert reason is not None, target
        assert f"{target} configures the checks" in reason


def test_other_files_tools_and_events_go_through() -> None:
    assert guard(event("portal-impl/src/CheckstyleUtil.java")) is None
    assert guard(event("modules/apps/foo/build.gradle")) is None
    assert guard(event("checkstyle.xml", tool="Read")) is None
    assert guard({**event("checkstyle.xml"), "hook_event_name": "PostToolUse"}) is None
    assert guard({"hook_event_name": "PreToolUse", "tool_name": "Edit"}) is None
