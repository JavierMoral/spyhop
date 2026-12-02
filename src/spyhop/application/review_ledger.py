"""The findings that the code-review-loop of a run leaves open.

The loop keeps a ledger in the Git directory of the worktree, with one row for
each finding: its ID, its severity and its decision (Apply, Decline, Defer,
Skip or Open). A finding stays open when the decision is Defer, Skip or Open,
or when the loop declines a critical or high finding."""

import re
from dataclasses import dataclass
from pathlib import Path

from spyhop.application.context_builder import worktree_git_dir
from spyhop.domain.exceptions import SpyhopError
from spyhop.domain.models import Worktree

LEDGER_DIR = "code-review-loop"

# | ID | Fingerprint | Round | Sources | Location | Severity | Finding | Class | Reason | Change |
_COLUMNS = 10
_ID, _SEVERITY, _FINDING, _DECISION = 0, 5, 6, 7

_FINDING_ID = re.compile(r"(CRIT|HIGH|MED|LOW)\d+")
_CELL_SEPARATOR = re.compile(r"(?<!\\)\|")
_OPEN_DECISIONS = ("Defer", "Open", "Skip")
_SEVERE = ("critical", "high")


@dataclass(frozen=True)
class OpenFinding:
    id: str
    severity: str
    decision: str
    finding: str


def ledger_file(worktree: Worktree) -> Path:
    return worktree_git_dir(worktree.path) / LEDGER_DIR / f"{worktree.branch_name}-ledger.md"


def open_findings(worktree: Worktree) -> list[OpenFinding]:
    """The open findings of the ledger, in the order of the ledger. A later
    row of the same ID replaces the earlier one. No ledger gives no
    findings."""

    try:
        lines = ledger_file(worktree).read_text().splitlines()
    except (OSError, SpyhopError):
        return []

    rows: dict[str, OpenFinding] = {}

    for line in lines:
        cells = [cell.strip() for cell in _CELL_SEPARATOR.split(line.strip())[1:-1]]

        if len(cells) != _COLUMNS or not _FINDING_ID.fullmatch(cells[_ID]):
            continue

        rows[cells[_ID]] = OpenFinding(
            cells[_ID], cells[_SEVERITY], cells[_DECISION], cells[_FINDING]
        )

    return [
        row
        for row in rows.values()
        if row.decision in _OPEN_DECISIONS
        or (row.decision == "Decline" and row.severity in _SEVERE)
    ]
