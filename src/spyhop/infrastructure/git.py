"""The few local Git questions Orca does not answer. Read-only, except
`refresh_branch`, which only fast-forwards. A Git command on a large
repository can take seconds, so the async code runs these functions in a
thread (`asyncio.to_thread`). A thread cannot be cancelled, so a stop of the
daemon can wait for a Git command up to its timeout."""

import os
import subprocess
from pathlib import Path

_TIMEOUT = 30

# A fetch of one branch of a large repository takes longer than a local
# command. The launch of the runs waits for it, so it stays short.
_FETCH_TIMEOUT = 60

# A fast-forward over many commits checks out many files. A stop in the
# middle leaves the worktree half updated, so the limit is long.
_MERGE_TIMEOUT = 600

# The test directories and modules, which code_changes leaves out.
_NOT_TESTS = (
    ".",
    ":(exclude,glob)**/test/**",
    ":(exclude,glob)**/tests/**",
    ":(exclude,glob)**/testIntegration/**",
    ":(exclude,glob)**/*-test/**",
)


def branch_exists(repository: Path, branch: str) -> bool:
    try:
        completed = subprocess.run(
            [
                "git",
                "-C",
                str(repository),
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/heads/{branch}",
            ],
            capture_output=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False

    return completed.returncode == 0


def has_changes(worktree: Path) -> bool:
    """Whether `orca worktree rm` would refuse the worktree: modified or
    untracked files, excluded ones aside. An unreadable worktree counts as
    changed, so nothing is retried on a guess."""

    return bool(changes(worktree))


def changes(worktree: Path) -> list[str]:
    """The lines of `git status --porcelain` of the worktree. An unreadable
    worktree gives one line that says so."""

    try:
        completed = subprocess.run(
            ["git", "-C", str(worktree), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return [f"git status failed: {error}"]

    if completed.returncode != 0:
        return [f"git status failed: {completed.stderr.strip()}"]

    return completed.stdout.splitlines()


def refresh_branch(worktree: Path, branch: str) -> str:
    """Fast-forwards ``branch`` in ``worktree`` to ``origin/<branch>`` when
    that is safe: HEAD is on the branch, the worktree has no changes, and the
    branch is only behind origin. Otherwise the worktree stays as it is.
    Returns what happened, or why nothing happened."""

    if _git(worktree, "symbolic-ref", "--quiet", "--short", "HEAD") != branch:
        return f"not refreshed from origin: HEAD is not on {branch}"

    if has_changes(worktree):
        return "not refreshed from origin: the worktree has uncommitted changes"

    remote = f"origin/{branch}"
    failure = _run(
        worktree,
        _FETCH_TIMEOUT,
        "fetch",
        "--quiet",
        "origin",
        f"+refs/heads/{branch}:refs/remotes/{remote}",
    )

    if failure is not None:
        return f"not refreshed from origin: the fetch failed: {failure}"

    counts = (
        _git(worktree, "rev-list", "--left-right", "--count", f"HEAD...{remote}") or ""
    ).split()

    if len(counts) != 2 or not all(count.isdigit() for count in counts):
        return f"not refreshed from origin: cannot compare {branch} with {remote}"

    ahead, behind = int(counts[0]), int(counts[1])

    if ahead > 0 and behind > 0:
        return (
            f"not refreshed from origin: {branch} has {ahead} commits that {remote} "
            f"does not have, and {remote} has {behind} that {branch} does not have"
        )

    if ahead > 0:
        return f"{branch} has {ahead} commits that {remote} does not have"

    if behind == 0:
        return f"{branch} is up to date with {remote}"

    failure = _run(worktree, _MERGE_TIMEOUT, "merge", "--ff-only", "--quiet", remote)

    if failure is not None:
        return (
            f"not refreshed from origin: the fast-forward to {remote} failed, so check "
            f"the worktree: {failure}"
        )

    return f"fast-forwarded {branch} by {behind} commits to {remote}"


def _run(worktree: Path, timeout: float, *arguments: str) -> str | None:
    """Runs a Git command that changes the repository. Returns None when it
    succeeds, or the reason of its failure. Git asks for no credentials."""

    try:
        completed = subprocess.run(
            ["git", "-C", str(worktree), *arguments],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired:
        return f"git {arguments[0]} did not finish in {timeout:g} seconds"
    except OSError as error:
        return str(error)

    if completed.returncode == 0:
        return None

    # The first line gives the error, and the lines after it give hints.

    lines = completed.stderr.strip().splitlines()

    return lines[0] if lines else f"git {arguments[0]} exited with {completed.returncode}"


def head(worktree: Path) -> str | None:
    """The full SHA of HEAD, or None when Git cannot tell."""

    return _rev_parse(worktree, "HEAD")


def top_level(path: Path) -> Path | None:
    """The root of the worktree that holds ``path``, or None outside Git."""

    found = _rev_parse(path, "--show-toplevel")

    return Path(found) if found else None


def merge_base(worktree: Path, base_branch: str) -> str | None:
    """The SHA where HEAD leaves the base branch, or None when Git cannot
    tell. The base branch is the first of ``upstream/<base_branch>``,
    ``origin/<base_branch>`` and ``<base_branch>`` that exists."""

    for ref in (f"upstream/{base_branch}", f"origin/{base_branch}", base_branch):
        if _git(worktree, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") is not None:
            return _git(worktree, "merge-base", ref, "HEAD")

    return None


def code_changes(worktree: Path, base: str) -> str | None:
    """The files that HEAD changes since ``base``, without the test files,
    with the object of each file before and after. None when Git cannot
    tell."""

    return _output(
        worktree,
        "diff",
        "--raw",
        "--no-abbrev",
        "--no-renames",
        base,
        "HEAD",
        "--",
        *_NOT_TESTS,
    )


def patch(worktree: Path, base: str) -> str | None:
    """The changes of HEAD since ``base``, without context lines. None when
    Git cannot tell."""

    return _output(
        worktree, "diff", "--no-color", "--no-renames", "--no-ext-diff", "--unified=0", base, "HEAD"
    )


def _rev_parse(path: Path, argument: str) -> str | None:
    return _git(path, "rev-parse", argument)


def _git(path: Path, *arguments: str) -> str | None:
    """The output of a read-only Git command, or None when it fails or has no
    output."""

    return _output(path, *arguments) or None


def _output(path: Path, *arguments: str) -> str | None:
    """The output of a read-only Git command, which can be empty, or None
    when it fails."""

    try:
        completed = subprocess.run(
            ["git", "-C", str(path), *arguments],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    if completed.returncode != 0:
        return None

    return completed.stdout.strip()
