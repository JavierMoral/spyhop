"""Finds the changes of the fix rounds that make the checks less strict: a
change of a file that configures the checks, fewer assertions in a test
file, and a test that the change disables. Assertions count over all the
test files together, so a test that moves to another file weakens nothing.
The checkpoints compare the branch with its base, so they do not see a test
that the branch adds and a fix round then weakens."""

import re
from collections import Counter
from pathlib import PurePosixPath

from spyhop.infrastructure.config_guard import is_check_file

_FILE = re.compile(r"^diff --git a/.* b/(.*)$")

_ASSERTION = re.compile(r"\b(assert\w*|expect|verify|fail)\s*\(|^\s*assert\s")

_DISABLED = re.compile(
    r"@Ignore\b|@Disabled\b|\b(it|test|describe)\.skip\(|\bxit\(|@pytest\.mark\.skip"
)

_TEST_DIRECTORIES = {"test", "tests", "testIntegration"}


def is_test_file(path: str) -> bool:
    pure = PurePosixPath(path)

    return any(
        part in _TEST_DIRECTORIES or part.endswith("-test") for part in pure.parts[:-1]
    ) or pure.stem.endswith("Test")


def weakenings(patch: str) -> list[str]:
    """The changes of ``patch``, a `git diff --unified=0`, that make the
    checks less strict, one sentence for each."""

    check_files: list[str] = []
    removed: Counter[str] = Counter()
    added: Counter[str] = Counter()
    disabled: list[str] = []
    path = None
    in_hunk = False

    for line in patch.splitlines():
        if match := _FILE.match(line):
            path = match.group(1)
            in_hunk = False

            if is_check_file(path):
                check_files.append(path)
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and path is not None and is_test_file(path):
            sign, text = line[:1], line[1:]

            if sign == "-" and _ASSERTION.search(text):
                removed[path] += 1
            elif sign == "+" and _ASSERTION.search(text):
                added[path] += 1

            if sign == "+" and _DISABLED.search(text) and path not in disabled:
                disabled.append(path)

    fewer = sum(removed.values()) > sum(added.values())

    return (
        [f"changes {path}, which configures the checks" for path in check_files]
        + [
            f"removes {removed[path] - added[path]} assertions from {path}"
            for path in removed
            if fewer and removed[path] > added[path]
        ]
        + [f"disables a test in {path}" for path in disabled]
    )
