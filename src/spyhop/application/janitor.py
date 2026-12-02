"""Removes the worktrees of closed tickets.

Detection uses the ticket's current status, not a transition: removing is
idempotent, and closures that happened while Spyhop was stopped are covered.
The query does not filter by assignee, because closing a ticket often changes
it.

ACTIVE → REMOVING → REMOVED, or CLEANUP_BLOCKED when Orca refuses to remove
the worktree (uncommitted changes, since removal is never forced). A blocked
worktree is retried once it is clean, or on `spyhop cleanup`. One left in
REMOVING (Orca unavailable, Spyhop stopped mid-way) is resumed next cycle.
"""

import asyncio
import logging
import shutil
from collections.abc import Awaitable, Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path

from spyhop.application.launcher import PENDING
from spyhop.application.step_runner import unit_pattern
from spyhop.config.settings import CleanupSettings, RepositorySettings
from spyhop.domain.enums import WorktreeStatus
from spyhop.domain.exceptions import (
    JiraAuthenticationError,
    JiraError,
    OrcaCommandError,
    OrcaError,
    OrcaUnavailableError,
    SpyhopError,
    UnitError,
)
from spyhop.domain.models import Worktree
from spyhop.domain.protocols import (
    BoardMirror,
    JiraGateway,
    TerminalHost,
    UnitGateway,
    WorktreeHost,
    ensure_ready,
)
from spyhop.infrastructure.git import has_changes
from spyhop.infrastructure.persistence.repositories import RunRepository, WorktreeRepository
from spyhop.infrastructure.worktree_script import WorktreeScriptError, run_cleanup_script

_log = logging.getLogger(__name__)

TICKET_CLOSED = "ticket_closed"

# JQL `key in (…)` stays well under JIRA's query length limits.

_KEYS_PER_QUERY = 100


class ArchiveError(SpyhopError):
    """The CLAUDE-*.md files of a worktree were not copied to the archive."""


class Cleanup(StrEnum):
    REMOVED = "removed"
    BLOCKED = "blocked"


class WorktreeJanitor:
    def __init__(
        self,
        remover: "WorktreeRemover",
        runs: RunRepository,
        worktrees: WorktreeRepository,
        jira: JiraGateway,
        settings: CleanupSettings,
        has_changes: Callable[[Path], bool] = has_changes,
    ) -> None:
        self._remover = remover
        self._runs = runs
        self._worktrees = worktrees
        self._jira = jira
        self._settings = settings
        self._has_changes = has_changes

    async def sweep(self) -> list[Worktree]:
        """Cleans up what is due. Returns the worktrees it removed."""

        if not self._settings.enabled:
            return []

        due = self._worktrees.list_by_status(WorktreeStatus.REMOVING)
        candidates = self._worktrees.list_by_status(
            WorktreeStatus.ACTIVE, WorktreeStatus.CLEANUP_BLOCKED
        )
        # Pending runs without a worktree, such as one waiting for disk space,
        # are cancelled when their ticket closes; nothing else would end them.

        unstarted = [
            run
            for run in self._runs.list_by_status(*PENDING)
            if self._worktrees.find_current(run.issue_key) is None
        ]
        keys = {worktree.issue_key for worktree in candidates}
        keys.update(run.issue_key for run in unstarted)

        if keys:
            closed = await self._closed_keys(sorted(keys))

            due += [
                worktree
                for worktree in candidates
                if worktree.issue_key in closed and await self._may_remove(worktree)
            ]

            for run in unstarted:
                if run.issue_key in closed:
                    self._runs.mark_cancelled(run.id, TICKET_CLOSED)

                    _log.info(
                        "%s: run %s cancelled before it started (%s)",
                        run.issue_key,
                        run.id,
                        TICKET_CLOSED,
                    )

        if not due:
            return []

        try:
            await self._remover.ensure_ready()
        except OrcaUnavailableError as error:
            _log.info("%d worktree(s) waiting for Orca to be removed: %s", len(due), error)

            return []

        removed = []

        for worktree in due:
            try:
                if await self._remover.clean_up(worktree, TICKET_CLOSED) is Cleanup.REMOVED:
                    removed.append(worktree)
            except (ArchiveError, OrcaError, WorktreeScriptError) as error:
                _log.warning("%s: removal will resume next cycle: %s", worktree.issue_key, error)

        return removed

    async def _may_remove(self, worktree: Worktree) -> bool:
        """A blocked worktree is retried only once nothing would block it."""

        if worktree.status is not WorktreeStatus.CLEANUP_BLOCKED:
            return True

        return not worktree.path.exists() or not await asyncio.to_thread(
            self._has_changes, worktree.path
        )

    async def _closed_keys(self, keys: Sequence[str]) -> set[str]:
        closed: set[str] = set()

        for start in range(0, len(keys), _KEYS_PER_QUERY):
            batch = keys[start : start + _KEYS_PER_QUERY]

            try:
                issues = await self._jira.search(
                    closed_tickets_jql(batch, self._settings), ["status"], changelog=False
                )
            except JiraAuthenticationError:
                raise
            except JiraError as error:
                _log.warning("Could not check which tickets are closed: %s", error)

                return closed

            closed.update(issue["key"] for issue in issues)

        return closed


class WorktreeRemover:
    """Removes one worktree: used by the janitor and by `spyhop cleanup`."""

    def __init__(
        self,
        runs: RunRepository,
        worktrees: WorktreeRepository,
        worktree_host: WorktreeHost,
        terminal_host: TerminalHost,
        board: BoardMirror,
        units: UnitGateway,
        repositories: Mapping[str, RepositorySettings] | None = None,
        cleanup_script: Callable[[Path, Worktree, float], Awaitable[None]] = run_cleanup_script,
        archive_dir: Path | None = None,
    ) -> None:
        self._runs = runs
        self._worktrees = worktrees
        self._worktree_host = worktree_host
        self._terminal_host = terminal_host
        self._board = board
        self._units = units
        self._repositories = {
            repository.path: repository for repository in (repositories or {}).values()
        }
        self._cleanup_script = cleanup_script
        self._archive_dir = archive_dir

    async def ensure_ready(self) -> None:
        await ensure_ready(self._worktree_host, self._terminal_host)

    async def clean_up(self, worktree: Worktree, reason: str) -> Cleanup:
        """Cancels the ticket's active run, stops its agents and its
        checkpoints, copies the CLAUDE-*.md files to the archive, removes the
        worktree and then runs the repository's cleanup script. Raises
        OrcaUnavailableError or OrcaUncertainError when the outcome is
        unknown, ArchiveError when the copy fails, and WorktreeScriptError
        when the cleanup script fails; the worktree then stays REMOVING, and
        the next attempt does the remaining steps again."""

        self._worktrees.mark_removing(worktree.id)

        for run in self._runs.list(issue_key=worktree.issue_key):
            self._runs.mark_cancelled(run.id, reason)

            _log.info("%s: run %s cancelled (%s)", run.issue_key, run.id, reason)

        for run in self._runs.list(issue_key=worktree.issue_key, include_terminal=True):
            try:
                await self._units.stop(unit_pattern(run.id))
            except UnitError as error:
                _log.warning("%s: checkpoints not stopped: %s", run.issue_key, error)

        # Only an error of the worktree host says that the worktree is gone or
        # that it cannot be removed.

        try:
            await self._terminal_host.close_terminals(worktree.orca_worktree_id)
        except OrcaCommandError as error:
            _log.warning("%s: terminals not closed: %s", worktree.issue_key, error)

        await asyncio.to_thread(self._archive, worktree)

        try:
            result = await self._worktree_host.remove_worktree(worktree.orca_worktree_id)
        except OrcaCommandError as error:
            if error.code == "selector_not_found":
                await self._run_cleanup_script(worktree)

                self._worktrees.mark_removed(worktree.id, "already gone from Orca")

                _log.info("%s: worktree %s was already removed", worktree.issue_key, worktree.path)

                return Cleanup.REMOVED

            await self._block(worktree, error.message)

            return Cleanup.BLOCKED

        await self._run_cleanup_script(worktree)

        self._worktrees.mark_removed(worktree.id)

        _log.info(
            "%s: worktree %s removed%s",
            worktree.issue_key,
            worktree.path,
            f"; branch {result.preserved_branch} kept because it is not merged"
            if result.preserved_branch
            else "",
        )

        return Cleanup.REMOVED

    def _archive(self, worktree: Worktree) -> None:
        if self._archive_dir is None:
            return

        target = self._archive_dir / worktree.issue_key / worktree.id

        try:
            for file in worktree.path.glob("CLAUDE-*.md"):
                target.mkdir(parents=True, exist_ok=True)

                shutil.copy2(file, target)
        except OSError as error:
            raise ArchiveError(f"CLAUDE-*.md files not copied to {target}: {error}") from error

        if target.exists():
            _log.info("%s: CLAUDE-*.md files copied to %s", worktree.issue_key, target)

    async def _run_cleanup_script(self, worktree: Worktree) -> None:
        repository = self._repositories.get(worktree.repository_path)

        if repository is None or repository.worktree_cleanup_script is None:
            return

        await self._cleanup_script(
            repository.worktree_cleanup_script,
            worktree,
            repository.worktree_cleanup_script_timeout,
        )

        _log.info(
            "%s: cleanup script %s done for %s",
            worktree.issue_key,
            repository.worktree_cleanup_script,
            worktree.path,
        )

    async def _block(self, worktree: Worktree, message: str) -> None:
        self._worktrees.mark_cleanup_blocked(worktree.id, message)

        _log.warning(
            "%s: worktree %s not removed: %s. Commit or discard the changes, "
            "or run `spyhop cleanup %s`",
            worktree.issue_key,
            worktree.path,
            message,
            worktree.issue_key,
        )

        try:
            await self._board.mark_card(
                worktree.orca_worktree_id,
                f"{worktree.issue_key} cerrado: Spyhop no pudo borrar el worktree "
                "porque tiene cambios sin commitear",
            )
        except OrcaError as error:
            _log.warning("%s: could not mark the Orca card: %s", worktree.issue_key, error)


def closed_tickets_jql(keys: Sequence[str], settings: CleanupSettings) -> str:
    conditions = []

    if settings.close_status_categories:
        conditions.append(f"statusCategory in ({_jql_list(settings.close_status_categories)})")

    if settings.close_statuses:
        conditions.append(f"status in ({_jql_list(settings.close_statuses)})")

    closed = " OR ".join(conditions) if conditions else "statusCategory = done"

    return f"key in ({', '.join(keys)}) AND ({closed})"


def _jql_list(values: Sequence[str]) -> str:
    return ", ".join(
        '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"' for value in values
    )
