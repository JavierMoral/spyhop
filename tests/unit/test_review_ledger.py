"""The findings that the code-review-loop leaves open in its ledger."""

from datetime import UTC, datetime
from pathlib import Path

from spyhop.application.review_ledger import OpenFinding, ledger_file, open_findings
from spyhop.domain.enums import WorktreeStatus
from spyhop.domain.models import Worktree


def table_row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |\n"


COLUMNS = ("ID", "Fingerprint", "Round", "Sources", "Location", "Severity", "Finding", "Class")

HEADER = "# Ledger: LPD-1\n\n" + table_row(*COLUMNS, "Reason", "Change") + table_row(*["---"] * 10)


def worktree(path: Path) -> Worktree:
    (path / ".git").mkdir(parents=True, exist_ok=True)

    return Worktree(
        "w1",
        "LPD-1",
        "orca-1",
        path,
        path,
        "LPD-1",
        "master",
        datetime(2026, 1, 1, tzinfo=UTC),
        WorktreeStatus.ACTIVE,
        None,
        None,
    )


def row(finding_id: str, severity: str, decision: str, finding: str = "A finding") -> str:
    return table_row(
        finding_id,
        f"f::{finding_id}",
        "1",
        "code-review",
        "A.java:1",
        severity,
        finding,
        decision,
        "A reason",
        "-",
    )


def test_the_open_findings_are_the_deferred_skipped_open_and_severe_declined_ones(
    tmp_path: Path,
) -> None:
    current = worktree(tmp_path)
    ledger = ledger_file(current)

    ledger.parent.mkdir(parents=True)
    ledger.write_text(
        HEADER
        + row("HIGH1", "high", "Apply")
        + row("HIGH2", "high", "Decline", "404 \\| 403")
        + row("MED1", "medium", "Decline")
        + row("MED2", "medium", "Defer")
        + row("LOW1", "low", "Skip")
        + row("LOW2", "low", "Open")
        + table_row("HIGH2, MED2 (re-raised)", "see", "2", "-", "-", "-", "-", "-", "x", "-")
    )

    assert ledger == tmp_path / ".git" / "code-review-loop" / "LPD-1-ledger.md"
    assert open_findings(current) == [
        OpenFinding("HIGH2", "high", "Decline", "404 \\| 403"),
        OpenFinding("MED2", "medium", "Defer", "A finding"),
        OpenFinding("LOW1", "low", "Skip", "A finding"),
        OpenFinding("LOW2", "low", "Open", "A finding"),
    ]


def test_a_later_row_of_the_same_finding_gives_its_decision(tmp_path: Path) -> None:
    current = worktree(tmp_path)
    ledger = ledger_file(current)

    ledger.parent.mkdir(parents=True)
    ledger.write_text(HEADER + row("MED1", "medium", "Defer") + row("MED1", "medium", "Apply"))

    assert open_findings(current) == []


def test_no_ledger_gives_no_findings(tmp_path: Path) -> None:
    assert open_findings(worktree(tmp_path)) == []


def test_a_path_that_is_not_a_worktree_gives_no_findings(tmp_path: Path) -> None:
    current = worktree(tmp_path)

    (tmp_path / ".git").rmdir()

    assert open_findings(current) == []
