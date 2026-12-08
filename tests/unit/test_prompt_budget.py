"""The prompts that Spyhop gives to the agents stay small: each one has a
budget of words. A prompt costs tokens in each turn that reads it, and a long
prompt makes the agent follow each rule less well.

When a change goes over a budget, remove or shorten other text of the file
first. Increase a budget only when the new text is necessary and nothing can
go. A new prompt file gets its budget here."""

from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2] / "src" / "spyhop"

PATTERNS = ("templates/*.md", "claude/agents/*.md", "claude/skills/*/SKILL.md")

BUDGETS = {
    "claude/agents/checkpoint-acceptance-criteria.md": 1650,
    "claude/agents/checkpoint-edge-cases.md": 1100,
    "claude/agents/checkpoint-existing-fix.md": 1000,
    "claude/agents/checkpoint-format.md": 850,
    "claude/agents/checkpoint-mutation.md": 1350,
    "claude/agents/checkpoint-ownership.md": 1150,
    "claude/agents/checkpoint-plan-alignment.md": 950,
    "claude/agents/checkpoint-regressions.md": 1550,
    "claude/agents/checkpoint-repro-steps.md": 1250,
    "claude/agents/checkpoint-reproduce.md": 1850,
    "claude/agents/checkpoint-security.md": 1450,
    "claude/agents/checkpoint-silent-failures.md": 1100,
    "claude/agents/checkpoint-ticket-info.md": 1150,
    "claude/agents/checkpoint-variants.md": 1050,
    "claude/agents/checkpoint-verify-fix.md": 1550,
    "claude/agents/custom-pr-reviewer-naming.md": 3850,
    "claude/agents/custom-pr-reviewer-patterns.md": 1350,
    "claude/agents/custom-pr-reviewer.md": 7050,
    "claude/skills/code-review-loop/SKILL.md": 5100,
    "templates/bug_fix.md": 300,
    "templates/debugging.md": 200,
    "templates/dependencies.md": 250,
    "templates/feature.md": 50,
    "templates/fix.md": 400,
    "templates/red_green_tests.md": 400,
    "templates/supervisor.md": 2750,
    "templates/task.md": 950,
    "templates/technical_task.md": 50,
    "templates/turn.md": 750,
}


def prompt_files() -> list[str]:
    paths = [path for pattern in PATTERNS for path in ROOT.glob(pattern)]

    return sorted(str(path.relative_to(ROOT)) for path in paths)


def test_each_prompt_file_has_a_budget() -> None:
    assert prompt_files() == sorted(BUDGETS)


@pytest.mark.parametrize("name", sorted(BUDGETS))
def test_each_prompt_stays_in_its_budget(name: str) -> None:
    words = len((ROOT / name).read_text().split())

    assert words <= BUDGETS[name], (
        f"{name} has {words} words, more than its budget of {BUDGETS[name]}: "
        "remove or shorten other text first (see the docstring of this test)"
    )
