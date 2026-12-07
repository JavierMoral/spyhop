import subprocess
from pathlib import Path

import pytest

from spyhop.infrastructure import git as git_module
from spyhop.infrastructure.git import refresh_branch


def git(path: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *arguments],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def commit(path: Path, name: str) -> None:
    (path / name).write_text(name)
    git(path, "add", name)
    git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", name)


@pytest.fixture
def clones(tmp_path: Path) -> tuple[Path, Path]:
    """A worktree on LPD-1 and a second clone that pushes to the same
    origin."""

    origin = tmp_path / "origin.git"
    worktree = tmp_path / "worktree"
    other = tmp_path / "other"

    subprocess.run(["git", "init", "--quiet", "--bare", str(origin)], check=True)
    subprocess.run(["git", "clone", "--quiet", str(origin), str(worktree)], check=True)
    git(worktree, "checkout", "--quiet", "-b", "LPD-1")
    commit(worktree, "a")
    git(worktree, "push", "--quiet", "origin", "LPD-1")
    subprocess.run(["git", "clone", "--quiet", "-b", "LPD-1", str(origin), str(other)], check=True)

    return worktree, other


def test_a_clean_branch_behind_origin_is_fast_forwarded(clones: tuple[Path, Path]) -> None:
    worktree, other = clones
    commit(other, "b")
    commit(other, "c")
    git(other, "push", "--quiet", "origin", "LPD-1")

    assert refresh_branch(worktree, "LPD-1") == "fast-forwarded LPD-1 by 2 commits to origin/LPD-1"
    assert git(worktree, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")


def test_a_branch_up_to_date_stays(clones: tuple[Path, Path]) -> None:
    worktree, _ = clones

    assert refresh_branch(worktree, "LPD-1") == "LPD-1 is up to date with origin/LPD-1"


def test_a_branch_with_local_commits_stays(clones: tuple[Path, Path]) -> None:
    worktree, _ = clones
    commit(worktree, "b")
    head = git(worktree, "rev-parse", "HEAD")

    assert (
        refresh_branch(worktree, "LPD-1") == "LPD-1 has 1 commits that origin/LPD-1 does not have"
    )
    assert git(worktree, "rev-parse", "HEAD") == head


def test_a_branch_that_diverged_from_origin_stays(clones: tuple[Path, Path]) -> None:
    worktree, other = clones
    commit(other, "b")
    git(other, "push", "--quiet", "origin", "LPD-1")
    commit(worktree, "c")
    head = git(worktree, "rev-parse", "HEAD")

    assert refresh_branch(worktree, "LPD-1") == (
        "not refreshed from origin: LPD-1 has 1 commits that origin/LPD-1 does not have, "
        "and origin/LPD-1 has 1 that LPD-1 does not have"
    )
    assert git(worktree, "rev-parse", "HEAD") == head


def test_a_worktree_with_changes_stays(clones: tuple[Path, Path]) -> None:
    worktree, other = clones
    commit(other, "b")
    git(other, "push", "--quiet", "origin", "LPD-1")
    (worktree / "a").write_text("changed")
    head = git(worktree, "rev-parse", "HEAD")

    assert refresh_branch(worktree, "LPD-1") == (
        "not refreshed from origin: the worktree has uncommitted changes"
    )
    assert git(worktree, "rev-parse", "HEAD") == head


def test_a_worktree_on_another_branch_stays(clones: tuple[Path, Path]) -> None:
    worktree, _ = clones
    git(worktree, "checkout", "--quiet", "-b", "LPD-2")

    assert refresh_branch(worktree, "LPD-1") == "not refreshed from origin: HEAD is not on LPD-1"


def test_a_branch_that_origin_does_not_have_stays(clones: tuple[Path, Path]) -> None:
    worktree, _ = clones
    git(worktree, "checkout", "--quiet", "-b", "LPD-2")

    outcome = refresh_branch(worktree, "LPD-2")

    assert outcome.startswith("not refreshed from origin: the fetch failed: ")
    assert "LPD-2" in outcome


def test_a_failed_fast_forward_gives_the_reason(clones: tuple[Path, Path]) -> None:
    worktree, other = clones
    commit(other, "b")
    git(other, "push", "--quiet", "origin", "LPD-1")
    # A Git process that stopped and left its lock.
    (worktree / ".git" / "index.lock").touch()
    head = git(worktree, "rev-parse", "HEAD")

    outcome = refresh_branch(worktree, "LPD-1")

    assert outcome.startswith(
        "not refreshed from origin: the fast-forward to origin/LPD-1 failed, so check the "
        "worktree: "
    )
    assert "index.lock" in outcome
    assert git(worktree, "rev-parse", "HEAD") == head


def test_output_that_is_not_two_counts_stops_the_refresh(
    clones: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    worktree, _ = clones
    real = git_module._git

    def answer(path: Path, *arguments: str) -> str | None:
        return "unexpected" if arguments[0] == "rev-list" else real(path, *arguments)

    monkeypatch.setattr(git_module, "_git", answer)

    assert refresh_branch(worktree, "LPD-1") == (
        "not refreshed from origin: cannot compare LPD-1 with origin/LPD-1"
    )
