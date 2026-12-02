"""The supervisor session: one interactive Claude session for each worktree,
in an Orca terminal, that tells the user about the runs of the worktree.

Spyhop sends it the progress of the run and the reasons why the run waits for
a person. The session explains a wait from the reports, and runs a Spyhop
command only when the user asks for it. It changes no file.

The worktree row keeps the terminal and the pane of the session. The
supervisor uses the pane to keep the session out of the agents of the run.
When Orca refuses the handle, the session continues in the terminal that
shows the same pane, if Orca gave it a new handle. When the pane is gone, for
example because the user closed it, the next message starts a new session.
A message never stops the supervision: an error of Orca only goes to the log.
"""

import logging
import shlex
from pathlib import Path

from spyhop.application.context_builder import ContextBuilder
from spyhop.domain.exceptions import OrcaCommandError, OrcaError
from spyhop.domain.models import Worktree
from spyhop.domain.protocols import BoardMirror, TerminalHost
from spyhop.infrastructure.agent_state import read_state
from spyhop.infrastructure.persistence.repositories import WorktreeRepository

_log = logging.getLogger(__name__)

TITLE = "spyhop"

PREFIX = "[spyhop]"

# The terminal of a worktree whose session Spyhop cannot use: Orca gave no
# handle or no pane. Spyhop starts no other session there.

UNUSABLE = "unusable"

# The prompt bar color of the session, apart from the colors of the agents.

COLOR = "violet"

# The session only reads. It runs without permission prompts: a prompt
# blocks the messages of Spyhop. The prompt of the session tells it to run a
# Spyhop command only when the user asks.

DISALLOWED_TOOLS = ("Edit", "Write", "NotebookEdit")


class SupervisorSession:
    def __init__(
        self,
        worktrees: WorktreeRepository,
        terminal_host: TerminalHost,
        board: BoardMirror,
        context: ContextBuilder,
        spyhop: Path,
        model: str,
    ) -> None:
        self._worktrees = worktrees
        self._terminal_host = terminal_host
        self._board = board
        self._context = context
        self._spyhop = spyhop
        self._model = model

    async def tell(self, worktree: Worktree, text: str) -> bool:
        """Sends a progress message to the session of the worktree. Returns
        False when the message did not reach a session that can get it."""

        message = f"{PREFIX} {worktree.issue_key}: {text}"

        # Read again: an earlier message of the same cycle can have started
        # the session.

        current = self._worktrees.get(worktree.id) or worktree

        if current.supervisor_terminal == UNUSABLE:
            return True

        if current.supervisor_terminal is not None:
            try:
                await self._terminal_host.send_prompt(current.supervisor_terminal, message)

                return True
            except OrcaCommandError as error:
                refusal = error
            except OrcaError as error:
                _log.warning(
                    "%s: message not sent to the supervisor session: %s", worktree.issue_key, error
                )

                return False

            handle = await self._find(current)

            if handle is not None:
                return await self._move(current, handle, message)

            _log.info(
                "%s: supervisor session gone (%s); starting a new one", worktree.issue_key, refusal
            )

        return await self._start(current, message)

    async def reopen(self, worktree: Worktree, text: str) -> bool:
        """Starts a new session for a worktree whose session ended, so that
        the user can talk with it before the next message of the run."""

        current = self._worktrees.get(worktree.id) or worktree

        if current.supervisor_terminal in (None, UNUSABLE):
            return False

        _log.info("%s: supervisor session ended; starting a new one", worktree.issue_key)

        return await self._start(current, f"{PREFIX} {worktree.issue_key}: {text}")

    def ended(self, worktree: Worktree, states_dir: Path) -> bool:
        """Whether the hooks of the session of the worktree recorded its end:
        the user closed it."""

        if worktree.supervisor_terminal in (None, UNUSABLE) or worktree.supervisor_pane_key is None:
            return False

        state = read_state(states_dir, worktree.supervisor_pane_key)

        return state is not None and state.state == "ended"

    async def alert(self, worktree: Worktree, text: str) -> bool:
        """Tells the session that the run waits for a person, and marks the
        card of the worktree unread. Returns False when the message did not
        reach the session."""

        delivered = await self.tell(worktree, f"ESPERA: {text}")

        try:
            await self._board.mark_card(worktree.orca_worktree_id, f"{worktree.issue_key}: {text}")
        except OrcaError as error:
            _log.warning("%s: could not mark the Orca card: %s", worktree.issue_key, error)

        return delivered

    async def _find(self, worktree: Worktree) -> str | None:
        """The new handle of the terminal that shows the pane of the session,
        or None when the pane is gone."""

        if worktree.supervisor_pane_key is None:
            return None

        try:
            handle = await self._terminal_host.find_terminal(
                worktree.orca_worktree_id, worktree.supervisor_pane_key
            )
        except OrcaError as error:
            _log.warning("%s: terminals of the worktree not read: %s", worktree.issue_key, error)

            return None

        return None if handle == worktree.supervisor_terminal else handle

    async def _move(self, worktree: Worktree, handle: str, message: str) -> bool:
        self._worktrees.set_supervisor(worktree.id, handle, worktree.supervisor_pane_key)

        _log.info("%s: supervisor session now has the handle %s", worktree.issue_key, handle)

        try:
            await self._terminal_host.send_prompt(handle, message)
        except OrcaError as error:
            _log.warning(
                "%s: message not sent to the supervisor session: %s", worktree.issue_key, error
            )

            return False

        return True

    async def _start(self, worktree: Worktree, message: str) -> bool:
        prompt = self._context.supervisor_prompt(
            worktree.issue_key, worktree.path, self._spyhop, message
        )

        # The prompt comes before --disallowed-tools, which takes all the
        # words after it. env keeps the title of the tab for any shell.

        command = shlex.join(
            [
                "env",
                "CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1",
                "claude",
                prompt,
                "--name",
                TITLE,
                "--model",
                self._model,
                "--dangerously-skip-permissions",
                "--disallowed-tools",
                *DISALLOWED_TOOLS,
            ]
        )

        try:
            terminal = await self._terminal_host.create_terminal(
                worktree.orca_worktree_id, TITLE, command
            )
        except OrcaError as error:
            _log.warning("%s: supervisor session not started: %s", worktree.issue_key, error)

            return False

        if terminal.handle is None or terminal.pane_key is None:
            await self._give_up(worktree, terminal.handle)

            return True

        self._worktrees.set_supervisor(worktree.id, terminal.handle, terminal.pane_key)

        _log.info("%s: supervisor session %s started", worktree.issue_key, terminal.handle)

        try:
            await self._terminal_host.send_prompt(terminal.handle, f"/color {COLOR}")
        except OrcaError as error:
            _log.warning("%s: supervisor session without color: %s", worktree.issue_key, error)

        return True

    async def _give_up(self, worktree: Worktree, handle: str | None) -> None:
        """Without a pane, the supervisor cannot keep the session out of the
        agents of the run, so Spyhop closes it. Without a handle, Spyhop
        cannot send it messages, and a new session for each message would
        open a tab each time."""

        if handle is not None:
            try:
                await self._terminal_host.close_terminal(handle)
            except OrcaError as error:
                _log.warning(
                    "%s: supervisor session %s without a pane not closed: %s",
                    worktree.issue_key,
                    handle,
                    error,
                )

        self._worktrees.set_supervisor(worktree.id, UNUSABLE, None)

        _log.warning(
            "%s: Orca gave no handle or no pane for the supervisor session; "
            "this worktree gets no supervisor session",
            worktree.issue_key,
        )
