"""The fact gate: the first change of each existing file waits for facts."""

from pathlib import Path
from typing import Any

from spyhop.infrastructure.fact_gate import gate


def event(root: Path, target: str, tool: str = "Edit", session: str = "s1") -> dict[str, Any]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": target},
        "session_id": session,
        "cwd": str(root),
    }


def test_the_first_change_of_a_file_waits_for_the_facts_and_the_second_goes_through(
    tmp_path: Path,
) -> None:
    root = tmp_path / "worktree"
    states = tmp_path / "gate"

    root.mkdir()
    (root / "App.java").write_text("class App {}\n")

    reason = gate(states, event(root, str(root / "App.java")))

    assert reason is not None
    assert "before you change App.java" in reason
    assert gate(states, event(root, "App.java")) is None
    assert gate(states, event(root, "App.java", session="s2")) is not None


def test_new_files_plan_files_other_tools_and_paths_outside_the_worktree_go_through(
    tmp_path: Path,
) -> None:
    root = tmp_path / "worktree"
    states = tmp_path / "gate"

    root.mkdir()
    (root / "CLAUDE-PLAN.md").write_text("plan\n")
    (root / "App.java").write_text("class App {}\n")
    (tmp_path / "Outside.java").write_text("class Outside {}\n")

    assert gate(states, event(root, "New.java", tool="Write")) is None
    assert gate(states, event(root, "CLAUDE-PLAN.md")) is None
    assert gate(states, event(root, "../Outside.java")) is None
    assert gate(states, event(root, "App.java", tool="Read")) is None
    assert gate(states, {**event(root, "App.java"), "hook_event_name": "PostToolUse"}) is None
