"""Spyhop configuration.

Precedence, lowest first: model defaults < config.yaml < SPYHOP_* environment
variables (nested with "__", for example SPYHOP_APPLICATION__DRY_RUN=true) <
command line options, which callers apply with ``model_copy``.
"""

from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from spyhop.config.paths import default_env_file, expand_path
from spyhop.domain.exceptions import ConfigurationError
from spyhop.domain.models import ChecksPhase, CommandPhase, Phase, validate_pipeline


def _expand(value: Any) -> Any:
    if isinstance(value, str | Path):
        return expand_path(value)

    return value


ExpandedPath = Annotated[Path, BeforeValidator(_expand)]


class ApplicationSettings(BaseModel):
    polling_interval: int = Field(default=45, ge=10)
    max_concurrent_agents: int = Field(default=1, ge=1)
    # No new worktree is created while the disk that would hold it has less
    # free space than this. 0 disables the check.
    min_free_disk_gb: float = Field(default=20, ge=0)
    dry_run: bool = True
    # The team of the user, as .github/CODEOWNERS of the repository names it,
    # for example @liferay-page-management. The ownership checkpoint makes
    # sure that the fix is in a component of this team.
    team: str | None = None
    # `spyhop status` marks a wait for a person that is older than this many
    # days and that nobody snoozed. 0: no mark.
    old_wait_days: float = Field(default=3, ge=0)


class JiraSettings(BaseModel):
    base_url: str
    user_env: str = "JIRA_API_USER"
    token_env: str = "JIRA_API_TOKEN"
    request_timeout: float = Field(default=20, gt=0)
    transition_margin_minutes: int = Field(default=5, ge=1)


class RepositorySettings(BaseModel):
    path: ExpandedPath
    default_base_branch: str = "master"
    setup: Literal["inherit", "run", "skip"] = "inherit"
    build_commands: list[str] = Field(default_factory=list)
    # Executable that creates new worktrees instead of Orca; see the README for
    # its contract. Orca's setup hooks do not run for the worktrees it creates.
    worktree_script: ExpandedPath | None = None
    worktree_script_timeout: float = Field(default=600, gt=0)
    # Executable run once Orca has removed a worktree, to remove what lives
    # next to it, such as a bundle of its own.
    worktree_cleanup_script: ExpandedPath | None = None
    worktree_cleanup_script_timeout: float = Field(default=600, gt=0)


class ChecksPhaseSettings(BaseModel):
    """A pipeline phase that runs checkpoints. Each checkpoint is a Claude
    Code subagent in checkpoint-<name>.md."""

    model_config = ConfigDict(extra="forbid")

    checks: list[str] = Field(min_length=1)
    on_fail: Literal["human", "fix"] = "human"
    rounds: int = Field(default=3, ge=1)


class AgentPhaseSettings(BaseModel):
    """A pipeline phase that starts a new agent session with a goal that
    Spyhop knows (ADR 0020)."""

    model_config = ConfigDict(extra="forbid")

    agent: Literal["plan", "implement"]


class ApprovalPhaseSettings(BaseModel):
    """A pipeline phase in which a person approves something before the run
    continues. Today a person approves only the plan (ADR 0020)."""

    model_config = ConfigDict(extra="forbid")

    approval: Literal["plan"]


class CommandPhaseSettings(BaseModel):
    """A pipeline phase in which a turn of the implementation session runs a
    command over the commits of the implementation (ADR 0020)."""

    model_config = ConfigDict(extra="forbid")

    command: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CodeReviewPhaseSettings(BaseModel):
    """The earlier form of a command phase."""

    model_config = ConfigDict(extra="forbid")

    code_review: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


# The strings plan, plan_review and implement and code_review: are the
# earlier forms of agent:, approval: and command:.
PipelineItem = (
    Literal["plan", "plan_review", "implement"]
    | AgentPhaseSettings
    | ApprovalPhaseSettings
    | CommandPhaseSettings
    | CodeReviewPhaseSettings
    | ChecksPhaseSettings
)


def _phase(item: PipelineItem) -> Phase:
    if isinstance(item, str):
        return item

    if isinstance(item, AgentPhaseSettings):
        return item.agent

    if isinstance(item, ApprovalPhaseSettings):
        return "plan_review"

    if isinstance(item, CommandPhaseSettings):
        return CommandPhase(item.command)

    if isinstance(item, CodeReviewPhaseSettings):
        return CommandPhase(item.code_review)

    return ChecksPhase(tuple(item.checks), item.on_fail, item.rounds)


class WorkflowSettings(BaseModel):
    name: str
    trigger_statuses: list[str] = Field(min_length=1)
    repository: str
    base_branch: str | None = None
    prompt: str
    # Without a pipeline: plan, plan_review and implement, or only
    # implement. With a pipeline, the pipeline decides.
    plan_review: bool = True
    # The name of a pipeline in the top-level pipelines.
    pipeline: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_checkpoints_key(cls, data: Any) -> Any:
        if isinstance(data, dict) and "checkpoints" in data:
            raise ValueError("checkpoints is replaced by pipeline; see pipelines in the README")

        return data

    @model_validator(mode="after")
    def _plan_review_or_pipeline(self) -> "WorkflowSettings":
        if self.pipeline is not None and "plan_review" in self.model_fields_set:
            raise ValueError("plan_review comes from the pipeline; remove it")

        return self


class ProjectSettings(BaseModel):
    enabled: bool = True
    workflows: dict[str, WorkflowSettings] = Field(default_factory=dict)


class PullRequestSettings(BaseModel):
    """The watcher of the pull requests of the worktrees. It only reads."""

    enabled: bool = False
    polling_interval: int = Field(default=300, ge=60)
    bot_logins: list[str] = Field(default_factory=lambda: ["liferay-continuous-integration"])
    # The branch that a bot forwards a pull request from. Empty: no forwards.
    forward_branch: str = "ci-forward-{branch}-pr-{number}-sender-{login}"
    # A comment that starts with this text says that the pull request merged.
    merged_comment: str = "Merged. Thank you."

    @field_validator("forward_branch")
    @classmethod
    def _known_placeholders(cls, value: str) -> str:
        try:
            value.format(branch="b", number=1, login="l")
        except (KeyError, IndexError, ValueError):
            raise ValueError("use only {branch}, {number} and {login}") from None

        return value


class OrcaSettings(BaseModel):
    executable: ExpandedPath | None = None
    startup_timeout: float = Field(default=30, gt=0)
    operation_timeout: float = Field(default=120, gt=0)
    # Board column id for cards whose plan awaits review. Orca assigns ids to
    # custom columns itself (status-N), so the default is a built-in column.

    plan_review_status: str = "in-review"

    # Board column that approves a plan: moving the card there makes Spyhop
    # send the implementation /goal to the agent. The card stays there when the
    # work is finished: with CLAUDE-RESULT.md written, it is the completion signal.

    plan_approved_status: str = "in-progress"

    @model_validator(mode="after")
    def _distinct_statuses(self) -> "OrcaSettings":
        if self.plan_approved_status == self.plan_review_status:
            raise ValueError("orca.plan_approved_status must differ from orca.plan_review_status")

        return self


class AgentSettings(BaseModel):
    provider: str = "claude"
    # The plan of a workflow with plan_review comes from a session on
    # plan_model. The implementation always comes from a session on model.
    plan_model: str = "opus"
    model: str = "sonnet"
    effort: str = "high"
    # How many times a turn that ends without a valid result gets one more
    # turn, before the run waits for a person.
    max_restarts: int = Field(default=1, ge=0)
    # A command, usually a slash command, that reviews the commits after the
    # implementation: a command phase for a pipeline without one.
    review_command: str | None = None
    # A checkpoint that runs longer than this counts as a FAIL.
    checkpoint_timeout_minutes: float = Field(default=180, gt=0)
    # A turn of an agent without a result after this time stops, and the
    # agent continues in a new turn.
    implement_timeout_minutes: float = Field(default=360, gt=0)
    # While a turn of an agent runs, the supervisor session gets its progress
    # every this many minutes. 0: no progress messages.
    progress_minutes: float = Field(default=15, ge=0)
    # A turn whose log does not change for stall_minutes, or whose last
    # loop_calls tool calls are the same call, waits for a person
    # (agent_stalled). The run goes on when the log changes. A checkpoint
    # whose log does not change for stall_minutes stops and counts as a FAIL.
    # 0: no check.
    stall_minutes: float = Field(default=60, ge=0)
    loop_calls: int = Field(default=8, ge=0)
    # A turn of a command phase without a result stops after this time, in
    # place of implement_timeout_minutes.
    code_review_timeout_minutes: float = Field(default=120, gt=0)
    # Refuse the first change of each existing file in a session of an agent,
    # until the agent gives its callers and tests (see fact_gate).
    fact_gate: bool = False

    @field_validator("review_command")
    @classmethod
    def _blank_review_command_is_none(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class KnowledgeSettings(BaseModel):
    # A command, usually a slash command, that the agent runs with keywords
    # of the ticket before it plans, to read findings of earlier tickets.
    recall_command: str | None = None
    # An executable that stores one finding. It gets the finding as JSON on
    # stdin and the source as its argument; see the README.
    write_script: ExpandedPath | None = None
    write_timeout: float = Field(default=60, gt=0)


class CleanupSettings(BaseModel):
    enabled: bool = True
    close_status_categories: list[str] = Field(default_factory=lambda: ["done"])
    close_statuses: list[str] = Field(default_factory=list)


class ServiceSettings(BaseModel):
    env_source: Literal["env_file", "login_shell"] = "env_file"
    env_file: ExpandedPath = Field(default_factory=default_env_file)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_nested_delimiter="__", env_prefix="SPYHOP_", extra="forbid"
    )

    application: ApplicationSettings = Field(default_factory=ApplicationSettings)
    jira: JiraSettings
    repositories: dict[str, RepositorySettings] = Field(default_factory=dict)
    projects: dict[str, ProjectSettings] = Field(default_factory=dict)
    pipelines: dict[str, list[PipelineItem]] = Field(default_factory=dict)
    orca: OrcaSettings = Field(default_factory=OrcaSettings)
    agents: AgentSettings = Field(default_factory=AgentSettings)
    knowledge: KnowledgeSettings = Field(default_factory=KnowledgeSettings)
    pull_requests: PullRequestSettings = Field(default_factory=PullRequestSettings)
    cleanup: CleanupSettings = Field(default_factory=CleanupSettings)
    service: ServiceSettings = Field(default_factory=ServiceSettings)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # The YAML file arrives as init kwargs; environment variables must win.

        return env_settings, init_settings

    @model_validator(mode="after")
    def _check_repository_aliases(self) -> "Settings":
        for project_key, project in self.projects.items():
            for issue_type, workflow in project.workflows.items():
                if workflow.repository not in self.repositories:
                    raise ValueError(
                        f"projects.{project_key}.workflows.{issue_type}.repository "
                        f"refers to unknown repository alias {workflow.repository!r}"
                    )

                if workflow.pipeline is not None and workflow.pipeline not in self.pipelines:
                    raise ValueError(
                        f"projects.{project_key}.workflows.{issue_type}.pipeline "
                        f"refers to unknown pipeline {workflow.pipeline!r}"
                    )

        return self

    @model_validator(mode="after")
    def _check_pipelines(self) -> "Settings":
        for name in self.pipelines:
            try:
                validate_pipeline(self.pipeline(name))
            except ValueError as error:
                raise ValueError(f"pipelines.{name}: {error}") from None

        return self

    def pipeline(self, name: str) -> tuple[Phase, ...]:
        return tuple(_phase(item) for item in self.pipelines[name])

    def enabled_projects(self) -> dict[str, ProjectSettings]:
        return {key: project for key, project in self.projects.items() if project.enabled}


def load_settings(config_file: Path) -> Settings:
    if not config_file.is_file():
        raise ConfigurationError(
            f"Configuration file not found: {config_file}. Run `spyhop config init`."
        )

    try:
        data = yaml.safe_load(config_file.read_text()) or {}
    except yaml.YAMLError as error:
        raise ConfigurationError(f"Invalid YAML in {config_file}: {error}") from error

    if not isinstance(data, dict):
        raise ConfigurationError(f"{config_file} must contain a mapping at the top level")

    try:
        return Settings(**data)
    except ValueError as error:
        raise ConfigurationError(f"Invalid configuration in {config_file}:\n{error}") from error
