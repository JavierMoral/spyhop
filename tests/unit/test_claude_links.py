from importlib.resources import files
from pathlib import Path

from spyhop.config.paths import bundled_claude_dir
from spyhop.config.settings import load_settings
from spyhop.doctor import Level, _check_checkpoints
from spyhop.infrastructure.claude_links import Link, link_claude_files


def bundled(tmp_path: Path) -> Path:
    root = tmp_path / "bundled"

    (root / "agents").mkdir(parents=True)
    (root / "agents" / "checkpoint-security.md").write_text("agent")
    (root / "skills" / "recall").mkdir(parents=True)
    (root / "scripts" / "reviewer").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "bin" / "agents-sync").write_text("command")

    return root


def test_agents_skills_scripts_and_commands_are_linked(tmp_path: Path) -> None:
    root = bundled(tmp_path)
    claude = tmp_path / "claude"
    local_bin = tmp_path / "bin"

    links = link_claude_files(root, claude, local_bin)

    assert links == [
        Link(
            claude / "agents" / "checkpoint-security.md",
            root / "agents" / "checkpoint-security.md",
            True,
        ),
        Link(claude / "skills" / "recall", root / "skills" / "recall", True),
        Link(claude / "scripts" / "reviewer", root / "scripts" / "reviewer", True),
        Link(local_bin / "agents-sync", root / "bin" / "agents-sync", True),
    ]
    assert (claude / "agents" / "checkpoint-security.md").read_text() == "agent"
    assert (claude / "skills" / "recall").readlink() == root / "skills" / "recall"
    assert (local_bin / "agents-sync").read_text() == "command"


def test_an_old_link_is_replaced(tmp_path: Path) -> None:
    root = bundled(tmp_path)
    target = tmp_path / "claude" / "agents" / "checkpoint-security.md"

    target.parent.mkdir(parents=True)
    target.symlink_to(tmp_path / "removed.md")

    link_claude_files(root, tmp_path / "claude", tmp_path / "bin")

    assert target.readlink() == root / "agents" / "checkpoint-security.md"


def test_a_file_that_is_not_a_link_is_kept(tmp_path: Path) -> None:
    root = bundled(tmp_path)
    target = tmp_path / "claude" / "agents" / "checkpoint-security.md"

    target.parent.mkdir(parents=True)
    target.write_text("mine")

    [link, *_] = link_claude_files(root, tmp_path / "claude", tmp_path / "bin")

    assert link.linked is False
    assert target.read_text() == "mine"


def test_the_bundled_checkpoints_give_the_example_pipelines(tmp_path: Path) -> None:
    config_file = tmp_path / "config.yaml"

    config_file.write_text((files("spyhop") / "templates" / "config.example.yaml").read_text())

    checks = _check_checkpoints(load_settings(config_file), bundled_claude_dir() / "agents")

    assert [check.level for check in checks] == [Level.OK, Level.OK, Level.OK]
