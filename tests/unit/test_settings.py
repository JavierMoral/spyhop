from importlib.resources import files
from pathlib import Path

import pytest

from spyhop.application.workflow_resolver import WorkflowResolver
from spyhop.config.settings import AgentSettings, load_settings
from spyhop.domain.exceptions import ConfigurationError
from spyhop.domain.models import ChecksPhase, CommandPhase
from tests.factories import settings


def test_example_configuration_is_valid(tmp_path: Path) -> None:
    config_file = tmp_path / "config.yaml"

    config_file.write_text((files("spyhop") / "templates" / "config.example.yaml").read_text())

    loaded = load_settings(config_file)

    assert loaded.application.dry_run is True
    assert loaded.repositories["main"].path == Path.home() / "git" / "your-repository"
    assert loaded.service.env_source == "env_file"
    assert loaded.pipeline("bug") == (
        ChecksPhase(("existing-fix", "ticket-info", "repro-steps", "reproduce"), "human"),
        "plan",
        "plan_review",
        ChecksPhase(("ownership",), "human"),
        "implement",
        ChecksPhase(
            (
                "format",
                "regressions",
                "verify-fix",
                "edge-cases",
                "mutation",
                "variants",
                "security",
                "silent-failures",
                "plan-alignment",
            ),
            "fix",
            3,
        ),
    )
    assert loaded.pipeline("technical_task") == (
        ChecksPhase(("ticket-info",), "human"),
        "plan",
        "plan_review",
        "implement",
        ChecksPhase(
            (
                "format",
                "regressions",
                "edge-cases",
                "security",
                "silent-failures",
                "plan-alignment",
                "acceptance-criteria",
            ),
            "fix",
            3,
        ),
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("  ", None),
        (" /code-review-loop --rounds 2 ", "/code-review-loop --rounds 2"),
    ],
)
def test_blank_review_command_means_no_review(value: str | None, expected: str | None) -> None:
    assert AgentSettings(review_command=value).review_command == expected


def test_environment_overrides_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_file = tmp_path / "config.yaml"

    config_file.write_text(
        "application:\n  dry_run: true\n  polling_interval: 60\n"
        "jira:\n  base_url: https://example.atlassian.net\n"
    )
    monkeypatch.setenv("SPYHOP_APPLICATION__DRY_RUN", "false")

    loaded = load_settings(config_file)

    assert loaded.application.dry_run is False
    assert loaded.application.polling_interval == 60


def test_paths_expand_home_and_variables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPOS", str(tmp_path))

    loaded = settings(tmp_path, repositories={"portal": {"path": "${REPOS}/portal"}})

    assert loaded.repositories["portal"].path == tmp_path / "portal"


def test_unknown_repository_alias_is_rejected(tmp_path: Path) -> None:
    config_file = tmp_path / "config.yaml"

    config_file.write_text(
        "jira:\n  base_url: https://example.atlassian.net\n"
        "projects:\n  LPD:\n    workflows:\n      Bug:\n        name: bug_fix\n"
        "        trigger_statuses: [In Progress]\n        repository: missing\n"
        "        prompt: bug_fix.md\n"
    )

    with pytest.raises(ConfigurationError, match="unknown repository alias 'missing'"):
        load_settings(config_file)


def test_missing_configuration_file_suggests_init(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="spyhop config init"):
        load_settings(tmp_path / "absent.yaml")


BUG = {
    "name": "bug_fix",
    "trigger_statuses": ["In Progress"],
    "repository": "portal",
    "prompt": "bug_fix.md",
}


def test_a_pipeline_gives_the_phases_and_the_plan_review(tmp_path: Path) -> None:
    loaded = settings(
        tmp_path,
        projects={"LPD": {"workflows": {"Bug": {**BUG, "pipeline": "bug"}}}},
        pipelines={
            "bug": [
                {"checks": ["ticket-info"]},
                "plan",
                "plan_review",
                "implement",
                {"code_review": " /code-review-loop --rounds 2 "},
                {"checks": ["regressions"], "on_fail": "fix", "rounds": 2},
            ]
        },
    )
    workflow = WorkflowResolver(loaded).resolve("LPD", "Bug")

    assert workflow is not None
    assert workflow.plan_review is True
    assert workflow.phases == (
        ChecksPhase(("ticket-info",)),
        "plan",
        "plan_review",
        "implement",
        CommandPhase("/code-review-loop --rounds 2"),
        ChecksPhase(("regressions",), "fix", 2),
    )
    assert workflow.checkpoints_around_implement() == (("ticket-info",), ("regressions",))


def test_the_phase_kinds_give_the_same_phases_as_the_earlier_forms(tmp_path: Path) -> None:
    loaded = settings(
        tmp_path,
        projects={"LPD": {"workflows": {"Bug": {**BUG, "pipeline": "kinds"}}}},
        pipelines={
            "earlier": [
                "plan",
                "plan_review",
                "implement",
                {"code_review": "/code-review-loop --rounds 2"},
                {"checks": ["regressions"]},
            ],
            "kinds": [
                {"agent": "plan"},
                {"approval": "plan"},
                {"agent": "implement"},
                {"command": " /code-review-loop --rounds 2 "},
                {"command": "/pr-check"},
                {"checks": ["regressions"]},
            ],
        },
    )
    workflow = WorkflowResolver(loaded).resolve("LPD", "Bug")

    assert workflow is not None
    assert workflow.plan_review is True
    assert workflow.phases == (
        "plan",
        "plan_review",
        "implement",
        CommandPhase("/code-review-loop --rounds 2"),
        CommandPhase("/pr-check"),
        ChecksPhase(("regressions",)),
    )
    assert loaded.pipeline("earlier") == workflow.phases[:4] + workflow.phases[5:]


def test_without_a_pipeline_plan_review_gives_the_phases(tmp_path: Path) -> None:
    loaded = settings(
        tmp_path, projects={"LPD": {"workflows": {"Bug": {**BUG, "plan_review": False}}}}
    )
    workflow = WorkflowResolver(loaded).resolve("LPD", "Bug")

    assert workflow is not None
    assert workflow.phases == ("implement",)
    assert workflow.checkpoints == ()


@pytest.mark.parametrize(
    ("pipeline", "error"),
    [
        (["plan", "plan_review"], "no implement step"),
        (["plan", "implement"], "plan and plan_review go together"),
        (["implement", "plan", "plan_review"], "in the order plan, plan_review, implement"),
        (["implement", "implement"], "implement is in the pipeline more than once"),
        (["plan", {"checks": ["a"]}, "plan_review", "implement"], "between plan and plan_review"),
        ([{"checks": ["a"], "on_fail": "fix"}, "implement"], "needs checks after the implement"),
        (["implement", {"checks": ["a"]}, {"checks": ["a"]}], "'a' is in the pipeline more"),
        (["review", "implement"], "Input should be"),
        (["implement", {"checks": []}], "at least 1 item"),
        (["implement", {"checks": ["a"], "rounds": 0}], "greater than or equal to 1"),
        ([{"code_review": "/review"}, "implement"], "command phase must come after the implement"),
        ([{"command": "/review"}, "implement"], "command phase must come after the implement"),
        (["implement", {"code_review": ""}], "at least 1 character"),
        (["implement", {"command": ""}], "at least 1 character"),
        (["implement", {"command": "   "}], "at least 1 character"),
        (["implement", {"code_review": " "}], "at least 1 character"),
        ([{"agent": "review"}, "implement"], "Input should be"),
        ([{"approval": "implement"}, "implement"], "Input should be"),
        ([{"agent": "implement"}, "implement"], "implement is in the pipeline more than once"),
        ([{"agent": "plan"}, "implement"], "plan and plan_review go together"),
    ],
)
def test_a_wrong_pipeline_is_rejected(tmp_path: Path, pipeline: list[object], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        settings(tmp_path, pipelines={"bug": pipeline})


@pytest.mark.parametrize(
    ("workflow", "error"),
    [
        ({**BUG, "pipeline": "missing"}, "unknown pipeline 'missing'"),
        ({**BUG, "pipeline": "bug", "plan_review": False}, "plan_review comes from the pipeline"),
        ({**BUG, "checkpoints": ["regressions"]}, "checkpoints is replaced by pipeline"),
    ],
)
def test_a_workflow_with_a_wrong_pipeline_key_is_rejected(
    tmp_path: Path, workflow: dict[str, object], error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        settings(
            tmp_path,
            projects={"LPD": {"workflows": {"Bug": workflow}}},
            pipelines={"bug": ["implement"]},
        )


def test_without_the_pull_requests_section_the_watcher_is_off(tmp_path: Path) -> None:
    config = settings(tmp_path)

    assert config.pull_requests.enabled is False
    assert config.pull_requests.polling_interval == 300
    assert config.pull_requests.bot_logins == ["liferay-continuous-integration"]


def test_a_watcher_interval_below_a_minute_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="polling_interval"):
        settings(tmp_path, pull_requests={"polling_interval": 59})


def test_a_forward_branch_with_an_unknown_placeholder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="branch"):
        settings(tmp_path, pull_requests={"forward_branch": "ci-{unknown}"})
