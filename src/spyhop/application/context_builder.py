"""Prepares a worktree for its agent: CLAUDE-TASK.md, Git exclusions, permission
profile, and the /goal prompt that starts the work.

Templates come from ~/.config/spyhop/templates/ when present there, otherwise
from the package.
"""

import json
import re
from collections.abc import Sequence
from pathlib import Path

from jinja2 import (
    ChoiceLoader,
    Environment,
    FileSystemLoader,
    PackageLoader,
    StrictUndefined,
    TemplateError,
)

from spyhop.domain.exceptions import SpyhopError
from spyhop.domain.models import ResolvedWorkflow, TicketDetails

# Named CLAUDE-*.md so that liferay-portal's "ant clean" (and "ant all") keeps
# them: its git clean -X removes ignored files except those matching
# **/CLAUDE*.md, among others.

TASK_FILE = "CLAUDE-TASK.md"
PLAN_FILE = "CLAUDE-PLAN.md"
RESULT_FILE = "CLAUDE-RESULT.md"
SETTINGS_FILE = Path(".claude") / "settings.local.json"

# Anchored to the worktree root. info/exclude is shared by every worktree of a
# repository, which is fine: the patterns only name Spyhop's own files.

EXCLUDED_PATHS = (
    f"/{TASK_FILE}",
    f"/{PLAN_FILE}",
    f"/{RESULT_FILE}",
    f"/{SETTINGS_FILE}",
    # Written by /checkpoints: the verdicts and one report per checkpoint.
    "/CLAUDE-CHECKPOINTS.md",
    "/CLAUDE-CHECKPOINT-*.md",
    # Written by the implementation agent: a note for one checkpoint.
    "/CLAUDE-NOTE-*.md",
)


class ContextError(SpyhopError):
    pass


def template_environment(user_templates: Path) -> Environment:
    environment = Environment(
        loader=ChoiceLoader(
            [FileSystemLoader(user_templates), PackageLoader("spyhop", "templates")]
        ),
        autoescape=False,
        extensions=["jinja2.ext.do"],
        keep_trailing_newline=True,
        undefined=StrictUndefined,
    )

    environment.filters["fence"] = fence
    environment.filters["oneline"] = oneline

    return environment


class ContextBuilder:
    def __init__(
        self,
        templates: Environment,
        orca_executable: Path,
        recall_command: str | None = None,
        spyhop: Path = Path("spyhop"),
        team: str | None = None,
        fact_gate: bool = False,
    ) -> None:
        self._templates = templates
        self._fact_gate = fact_gate
        self._orca_executable = orca_executable
        self._recall_command = recall_command
        self._spyhop = spyhop
        self._team = team

    def prepare(
        self,
        worktree_path: Path,
        ticket: TicketDetails,
        workflow: ResolvedWorkflow,
    ) -> None:
        if not worktree_path.is_dir():
            raise ContextError(f"Worktree directory not found: {worktree_path}")

        task = self.render_task(ticket, workflow)
        settings = self.render_settings(workflow)

        (worktree_path / TASK_FILE).write_text(task)

        settings_file = worktree_path / SETTINGS_FILE

        settings_file.parent.mkdir(exist_ok=True)
        settings_file.write_text(settings)

        add_exclusions(git_exclude_file(worktree_path), EXCLUDED_PATHS)

    def render_task(self, ticket: TicketDetails, workflow: ResolvedWorkflow) -> str:
        """A command phase is its own turn, so the task has no Review
        section."""

        guidance = self._render(workflow.prompt).strip()

        return self._render(
            "task.md",
            ticket=ticket,
            workflow=workflow,
            guidance=guidance,
            orca=str(self._orca_executable),
            recall_command=self._recall_command,
            team=self._team,
        )

    def render_settings(self, workflow: ResolvedWorkflow) -> str:
        text = self._render(
            "settings.local.json.j2",
            build_commands=list(workflow.build_commands),
            orca_commands=self._orca_commands(),
            spyhop=str(self._spyhop),
            fact_gate=self._fact_gate,
        )

        try:
            json.loads(text)
        except ValueError as error:
            raise ContextError(
                f"settings.local.json.j2 does not render valid JSON: {error}"
            ) from error

        return text if text.endswith("\n") else text + "\n"

    def turn_prompt(
        self,
        issue_key: str,
        turn: str,
        root: Path,
        changes: str = "",
        command: str = "",
        new_session: bool = False,
        failed: Sequence[str] = (),
        planning: bool = False,
        minutes: float | None = None,
        stream: Path | None = None,
    ) -> str:
        """The prompt of a turn of a headless agent (see turn.md).

        ``turn``: ``plan`` (the plan, before the review of a person),
        ``replan`` (the changes to the plan that the person asks, in
        ``changes``), ``implement`` (after the plan is approved), ``full``
        (without a plan review), ``change`` (a change of the person after a
        completed run), ``code_review`` (a command phase, with ``command``),
        ``fix`` (the findings of the checkpoints in ``failed``), ``answer``
        (the answer of the person to the question of the agent, in
        ``changes``), ``message`` (a message of the person, in ``changes``),
        ``tests`` (the test commands of the result that Spyhop did not find
        in the Bash calls of the turn, in ``changes``, with the stream of
        that turn in ``stream``) or ``continue`` (after a turn that stopped
        without a valid end, with the problem in ``changes``).

        ``new_session``: the turn starts a new session after the session of
        the agent is gone. ``planning``: a turn of the plan agent, which
        changes no code, also a message or a continue turn. ``minutes``: the
        time that the turn has for its result."""

        text = self._render(
            "turn.md",
            turn=turn,
            issue_key=issue_key,
            root=str(root),
            changes=oneline(changes),
            command=command,
            new_session=new_session,
            failed=list(failed),
            planning=planning or turn in ("plan", "replan"),
            minutes=f"{minutes:g}" if minutes is not None else None,
            stream=str(stream) if stream is not None else "",
            spyhop=str(self._spyhop),
            orca=str(self._orca_executable),
        )

        return oneline(text)

    def supervisor_prompt(self, issue_key: str, worktree: Path, spyhop: Path, message: str) -> str:
        text = self._render(
            "supervisor.md",
            issue_key=issue_key,
            worktree=str(worktree),
            spyhop=str(spyhop),
            message=message,
        )

        return oneline(text)

    def _orca_commands(self) -> list[str]:
        # The agent may call Orca by name or by the absolute path in its goal;
        # permission rules match the literal command, so both are listed.

        return list(dict.fromkeys([self._orca_executable.name, str(self._orca_executable)]))

    def _render(self, name: str, **variables: object) -> str:
        try:
            return self._templates.get_template(name).render(**variables)
        except TemplateError as error:
            raise ContextError(f"Template {name}: {error}") from error


def fence(text: str) -> str:
    """Wraps untrusted text in a code fence it cannot close."""

    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    marker = "`" * max(3, longest + 1)

    return f"{marker}text\n{text.strip()}\n{marker}"


def oneline(text: str) -> str:
    return " ".join(text.split())


def git_exclude_file(worktree_path: Path) -> Path:
    """info/exclude of the repository, read from the common Git directory as
    Git does, so it also works for linked worktrees."""

    git_dir = worktree_git_dir(worktree_path)

    common_dir_file = git_dir / "commondir"

    if common_dir_file.is_file():
        common_dir = Path(common_dir_file.read_text().strip())

        if not common_dir.is_absolute():
            common_dir = (git_dir / common_dir).resolve()
    else:
        common_dir = git_dir

    return common_dir / "info" / "exclude"


def worktree_git_dir(worktree_path: Path) -> Path:
    """The Git directory of the worktree: ``.git`` itself, or the directory
    that the ``gitdir:`` line of a linked worktree gives."""

    dot_git = worktree_path / ".git"

    if dot_git.is_dir():
        return dot_git

    try:
        content = dot_git.read_text().strip()
    except OSError as error:
        raise ContextError(f"{worktree_path} is not a Git worktree: {error}") from None

    if not content.startswith("gitdir:"):
        raise ContextError(f"Unexpected {dot_git}: {content[:100]!r}")

    git_dir = Path(content.removeprefix("gitdir:").strip())

    if not git_dir.is_absolute():
        git_dir = (worktree_path / git_dir).resolve()

    return git_dir


def add_exclusions(exclude_file: Path, patterns: tuple[str, ...]) -> None:
    existing = exclude_file.read_text().splitlines() if exclude_file.exists() else []
    missing = [pattern for pattern in patterns if pattern not in existing]

    if not missing:
        return

    exclude_file.parent.mkdir(parents=True, exist_ok=True)

    lines = list(existing)

    if lines and lines[-1].strip():
        lines.append("")

    lines.append("# Added by Spyhop: files written for its agents")
    lines.extend(missing)

    exclude_file.write_text("\n".join(lines) + "\n")
