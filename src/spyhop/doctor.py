"""`spyhop doctor`: checks everything a machine needs before Spyhop can run.

Credential values are compared, never printed.
"""

import json
import os
import stat
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from jinja2 import TemplateError

from spyhop.application.checkpoint_planner import CheckpointPlanner
from spyhop.application.context_builder import template_environment
from spyhop.application.janitor import closed_tickets_jql
from spyhop.config.credentials import JiraCredentials, read_env_file
from spyhop.config.paths import (
    bundled_claude_dir,
    claude_agents_dir,
    claude_dir,
    local_bin_dir,
    systemd_user_unit_file,
    user_templates_dir,
)
from spyhop.config.settings import ProjectSettings, Settings, load_settings
from spyhop.domain.exceptions import GitHubError, JiraError, SpyhopError
from spyhop.domain.models import ChecksPhase
from spyhop.infrastructure.claude_links import claude_files, is_linked
from spyhop.infrastructure.disk import GIB, free_bytes
from spyhop.infrastructure.github import GitHubClient
from spyhop.infrastructure.jira.client import JiraClient
from spyhop.infrastructure.orca.discovery import check_runtime, find_orca_executable
from spyhop.infrastructure.process.command_runner import (
    CommandRunner,
    CommandTimeoutError,
    SubprocessRunner,
)
from spyhop.infrastructure.service.systemd import linger_enabled, unit_active


class Level(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Check:
    level: Level
    name: str
    detail: str


async def run_checks(config_file: Path) -> list[Check]:
    try:
        settings = load_settings(config_file)
    except SpyhopError as error:
        return [Check(Level.ERROR, "configuration", str(error))]

    checks = [Check(Level.OK, "configuration", str(config_file))]

    credentials, credential_checks = _check_credentials(settings)

    checks.extend(credential_checks)
    checks.extend(await _check_jira(settings, credentials))
    checks.extend(_check_repositories(settings))
    checks.append(_check_templates(settings))
    checks.append(_check_claude_links())
    checks.extend(_check_checkpoints(settings))
    checks.extend(await _check_browser(settings))

    if settings.knowledge.write_script is not None:
        checks.append(
            _check_worktree_script("write_script", settings.knowledge.write_script, "knowledge")
        )
    checks.extend(await _check_github(settings))
    checks.append(await _check_orca(settings))
    checks.extend(_check_service())

    return checks


def _check_credentials(settings: Settings) -> tuple[JiraCredentials | None, list[Check]]:
    names = (settings.jira.user_env, settings.jira.token_env)
    session = {name: os.environ.get(name) for name in names}
    checks = []

    if all(session.values()):
        checks.append(Check(Level.OK, "session credentials", ", ".join(names) + " are set"))
    else:
        missing = ", ".join(name for name, value in session.items() if not value)
        level = Level.WARNING if settings.service.env_source == "env_file" else Level.ERROR

        checks.append(Check(level, "session credentials", f"not set: {missing}"))

    if settings.service.env_source == "login_shell":
        return _credentials(settings, session), checks

    env_file = settings.service.env_file

    if not env_file.is_file():
        checks.append(
            Check(
                Level.ERROR, "credentials file", f"{env_file} not found; run `spyhop config init`"
            )
        )

        return None, checks

    mode = stat.S_IMODE(env_file.stat().st_mode)

    if mode & 0o077:
        checks.append(
            Check(Level.WARNING, "credentials file", f"{env_file} is mode {mode:o}; use 600")
        )

    values = read_env_file(env_file)
    missing_in_file = [name for name in names if not values.get(name)]

    if missing_in_file:
        checks.append(
            Check(Level.ERROR, "credentials file", f"{env_file} lacks {', '.join(missing_in_file)}")
        )

        return None, checks

    stale = [name for name in names if session.get(name) and session[name] != values[name]]

    if stale:
        checks.append(
            Check(
                Level.WARNING,
                "credentials file",
                f"{', '.join(stale)} differ from the session; update {env_file} after rotating",
            )
        )
    else:
        checks.append(Check(Level.OK, "credentials file", str(env_file)))

    return _credentials(settings, {name: values.get(name) for name in names}), checks


def _credentials(settings: Settings, values: dict[str, str | None]) -> JiraCredentials | None:
    user = values.get(settings.jira.user_env)
    token = values.get(settings.jira.token_env)

    return JiraCredentials(user=user, token=token) if user and token else None


async def _check_jira(settings: Settings, credentials: JiraCredentials | None) -> list[Check]:
    if credentials is None:
        return [Check(Level.ERROR, "jira", "skipped: no usable credentials")]

    try:
        async with JiraClient(
            settings.jira.base_url, credentials, settings.jira.request_timeout
        ) as jira:
            user = await jira.myself()
            checks = [
                Check(
                    Level.OK,
                    "jira",
                    f"{settings.jira.base_url} as {user.display_name} ({user.time_zone})",
                )
            ]

            for project_key, project in settings.enabled_projects().items():
                statuses = await jira.project_statuses(project_key)

                checks.append(_check_project(project_key, project, statuses))

            checks.append(await _check_cleanup(settings, jira))
    except SpyhopError as error:
        return [Check(Level.ERROR, "jira", str(error))]

    return checks


async def _check_cleanup(settings: Settings, jira: JiraClient) -> Check:
    """Runs the janitor's query once: JIRA rejects the whole query when one of
    close_statuses does not exist."""

    if not settings.cleanup.enabled:
        return Check(Level.OK, "cleanup", "disabled")

    sample = [f"{key}-1" for key in settings.enabled_projects()] or ["SPYHOP-1"]

    try:
        await jira.search(closed_tickets_jql(sample, settings.cleanup), ["status"], changelog=False)
    except JiraError as error:
        return Check(Level.ERROR, "cleanup", f"the closed-ticket query fails: {error}")

    closed = settings.cleanup.close_status_categories + settings.cleanup.close_statuses

    return Check(Level.OK, "cleanup", f"worktrees removed when tickets reach {', '.join(closed)}")


def _check_project(
    project_key: str, project: ProjectSettings, statuses: dict[str, list[str]] | None
) -> Check:
    name = f"project {project_key}"

    if statuses is None:
        return Check(Level.ERROR, name, "does not exist or is not visible to this user")

    problems = []

    for issue_type, workflow in project.workflows.items():
        if issue_type not in statuses:
            problems.append(f"no issue type {issue_type!r}")

            continue

        unknown = [
            status for status in workflow.trigger_statuses if status not in statuses[issue_type]
        ]

        if unknown:
            problems.append(f"{issue_type} has no status {', '.join(map(repr, unknown))}")

    if problems:
        return Check(Level.ERROR, name, "; ".join(problems))

    return Check(Level.OK, name, f"{len(project.workflows)} workflows match JIRA")


def _check_repositories(settings: Settings) -> list[Check]:
    if not settings.repositories:
        return [Check(Level.WARNING, "repositories", "none configured")]

    checks = []

    for alias, repository in settings.repositories.items():
        if not (repository.path / ".git").exists():
            checks.append(
                Check(
                    Level.ERROR, f"repository {alias}", f"{repository.path} is not a git checkout"
                )
            )
        else:
            checks.append(Check(Level.OK, f"repository {alias}", str(repository.path)))
            checks.append(
                _check_disk(alias, repository.path, settings.application.min_free_disk_gb)
            )

        if repository.worktree_script is not None:
            checks.append(_check_worktree_script(alias, repository.worktree_script))

        if repository.worktree_cleanup_script is not None:
            checks.append(
                _check_worktree_script(
                    alias, repository.worktree_cleanup_script, "worktree cleanup script"
                )
            )

    return checks


def _check_worktree_script(alias: str, script: Path, what: str = "worktree script") -> Check:
    name = f"{what} {alias}"

    if not script.is_file() or not os.access(script, os.X_OK):
        return Check(Level.ERROR, name, f"{script} is not an executable file")

    return Check(Level.OK, name, str(script))


def _check_disk(alias: str, path: Path, min_free_gb: float) -> Check:
    """Measured on the repository's disk; Orca's worktree directory, which the
    daemon measures, is usually on the same one."""

    free = free_bytes(path) / GIB
    name = f"disk {alias}"

    if min_free_gb <= 0:
        return Check(Level.OK, name, f"{free:.0f} GB free (no minimum)")

    if free < min_free_gb:
        return Check(
            Level.WARNING,
            name,
            f"{free:.1f} GB free, below min_free_disk_gb ({min_free_gb:g} GB): "
            "no new worktrees until space is freed",
        )

    return Check(Level.OK, name, f"{free:.0f} GB free (minimum {min_free_gb:g} GB)")


def _check_templates(settings: Settings, user_templates: Path | None = None) -> Check:
    user_templates = user_templates or user_templates_dir()
    environment = template_environment(user_templates)
    names = {"task.md", "turn.md", "fix.md", "supervisor.md", "settings.local.json.j2"} | {
        workflow.prompt
        for project in settings.enabled_projects().values()
        for workflow in project.workflows.values()
    }
    problems = []

    for name in sorted(names):
        try:
            environment.get_template(name)
        except TemplateError as error:
            problems.append(f"{name}: {error}")

    if problems:
        return Check(Level.ERROR, "templates", "; ".join(problems))

    custom = sorted(path.name for path in user_templates.glob("*") if path.name in names)

    return Check(
        Level.OK,
        "templates",
        f"{len(names)} found; customized in {user_templates}: {', '.join(custom) or 'none'}",
    )


def _check_claude_links(
    bundled: Path | None = None, claude: Path | None = None, local_bin: Path | None = None
) -> Check:
    """Each subagent, skill, and script directory of Spyhop must be a link in ~/.claude to its
    file in Spyhop, and each command a link in ~/.local/bin, or another version runs or none."""

    files = claude_files(
        bundled or bundled_claude_dir(), claude or claude_dir(), local_bin or local_bin_dir()
    )
    missing = [str(target) for source, target in files if not is_linked(source, target)]

    if missing:
        return Check(
            Level.ERROR,
            "claude links",
            f"not linked to Spyhop: {', '.join(missing)}; run `spyhop claude install`",
        )

    return Check(
        Level.OK,
        "claude links",
        f"{len(files)} subagents, skills, script directories, and commands are linked",
    )


def _check_checkpoints(settings: Settings, agents_dir: Path | None = None) -> list[Check]:
    """Plans each checks phase of each pipeline, so that a missing or invalid
    checkpoint file shows here and not in the middle of a run."""

    planner = CheckpointPlanner(agents_dir or claude_agents_dir())
    checks = []

    for name in settings.pipelines:
        phases = [phase for phase in settings.pipeline(name) if isinstance(phase, ChecksPhase)]
        problems = []

        for phase in phases:
            try:
                planner.plan(phase.checkpoints)
            except SpyhopError as error:
                problems.append(str(error))

        if problems:
            checks.append(Check(Level.ERROR, f"pipeline {name}", "; ".join(problems)))
        else:
            count = sum(len(phase.checkpoints) for phase in phases)

            checks.append(Check(Level.OK, f"pipeline {name}", f"{count} checkpoints are valid"))

    return checks


async def _check_browser(
    settings: Settings,
    agents_dir: Path | None = None,
    claude_settings: Path | None = None,
    runner: CommandRunner | None = None,
) -> list[Check]:
    """A checkpoint that needs a browser uses the Playwright plugin of Claude
    Code. The plugin must be on, and its server must start in a systemd user
    unit, with the environment of the units of the checkpoints."""

    planner = CheckpointPlanner(agents_dir or claude_agents_dir())
    names = set()

    for pipeline in settings.pipelines:
        for phase in settings.pipeline(pipeline):
            if isinstance(phase, ChecksPhase):
                for name in phase.checkpoints:
                    try:
                        if planner.read(name).browser:
                            names.add(name)
                    except SpyhopError:
                        pass  # _check_checkpoints shows it.

    if not names:
        return []

    needed = f"browser checkpoints: {', '.join(sorted(names))}"
    claude_settings = claude_settings or claude_dir() / "settings.json"

    try:
        plugins = json.loads(claude_settings.read_text()).get("enabledPlugins") or {}
    except (OSError, ValueError, AttributeError):
        plugins = {}

    if not any(key.startswith("playwright@") and value for key, value in plugins.items()):
        return [
            Check(
                Level.ERROR,
                "browser",
                f"{needed}; the playwright plugin is not on in {claude_settings}",
            )
        ]

    # The command of the server in the .mcp.json of the plugin.

    try:
        result = await (runner or SubprocessRunner()).run(
            [
                "systemd-run",
                "--user",
                "--wait",
                "--pipe",
                "--quiet",
                "--collect",
                "--",
                "npx",
                "@playwright/mcp@latest",
                "--version",
            ],
            180,
        )
    except (OSError, CommandTimeoutError) as error:
        return [Check(Level.ERROR, "browser", f"{needed}; the server does not start: {error}")]

    if result.exit_code != 0:
        output = (result.stderr.strip() or result.stdout.strip()).splitlines()

        return [
            Check(
                Level.ERROR,
                "browser",
                f"{needed}; the server of the playwright plugin does not start in a "
                f"systemd user unit: {' '.join(output) or result.exit_code}; "
                "give the units a PATH with Node 20 or later, "
                "for example in ~/.config/environment.d/",
            )
        ]

    return [Check(Level.OK, "browser", f"{needed}; playwright {result.stdout.strip()}")]


async def _check_github(settings: Settings, runner: CommandRunner | None = None) -> list[Check]:
    """gh must exist and be signed in, but only when the watcher of the pull
    requests is on."""

    if not settings.pull_requests.enabled:
        return []

    runner = runner or SubprocessRunner()

    try:
        login = await GitHubClient(runner).login()
    except GitHubError as error:
        return [Check(Level.ERROR, "github", str(error))]

    # The watcher reads the pages of a list with `gh api --paginate --slurp`.

    try:
        usage = (await runner.run(["gh", "api", "--help"], 30)).stdout
    except (OSError, CommandTimeoutError) as error:
        return [Check(Level.ERROR, "github", f"gh api --help: {error}")]

    if "--slurp" not in usage:
        return [Check(Level.ERROR, "github", "gh is too old: `gh api` has no --slurp; update gh")]

    return [Check(Level.OK, "github", f"gh signed in as {login}")]


async def _check_orca(settings: Settings) -> Check:
    try:
        executable = find_orca_executable(settings.orca.executable)
        info = await check_runtime(executable, settings.orca.startup_timeout)
    except SpyhopError as error:
        return Check(Level.ERROR, "orca", str(error))

    detail = f"{info.executable} (version {info.app_version or 'unknown'})"

    if not info.app_running:
        return Check(Level.WARNING, "orca", detail + "; the app is not running")

    return Check(Level.OK, "orca", f"{detail}, runtime {info.runtime_state}")


def _check_service() -> list[Check]:
    unit_file = systemd_user_unit_file()

    if not unit_file.exists():
        return [Check(Level.WARNING, "service", "not installed; run `spyhop service install`")]

    checks = [
        Check(
            Level.OK if unit_active() else Level.WARNING,
            "service",
            f"{unit_file} ({'active' if unit_active() else 'inactive'})",
        )
    ]

    linger = linger_enabled()

    if linger is not None:
        starts = "at boot" if linger else "when you log in"

        checks.append(
            Check(
                Level.OK, "linger", f"{'en' if linger else 'dis'}abled: the service starts {starts}"
            )
        )

    return checks
