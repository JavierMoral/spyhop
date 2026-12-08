from typing import Any

import pytest

from spyhop.application.checkpoint_reports import result_schema, usage_limit, validate

HEAD = "a" * 40


def payload(verdict: str, findings: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    data = {
        "verdict": verdict,
        "head": HEAD,
        "commands": [{"command": "./gradlew test", "result": "0"}],
        "findings": findings,
        **extra,
    }

    return {"exit_code": 0, "output": {"is_error": False, "structured_output": data}}


@pytest.mark.parametrize(
    ("severity", "proof", "expected"),
    [
        ("high", 5, "high"),
        ("high", 3, "high"),
        ("high", 2, "medium"),
        ("high", 1, "low"),
        ("medium", 2, "medium"),
        ("medium", 1, "low"),
        ("low", 1, "low"),
        ("high", None, "high"),
    ],
)
def test_a_finding_keeps_only_the_severity_that_its_proof_supports(
    severity: str, proof: int | None, expected: str
) -> None:
    finding: dict[str, Any] = {"severity": severity, "summary": "s"}

    if proof is not None:
        finding["proof"] = proof

    [weighed] = (validate(payload("FAIL", [finding]), HEAD).data or {})["findings"]

    assert weighed["severity"] == expected
    assert weighed.get("reported_severity") == (severity if expected != severity else None)


def test_a_fail_keeps_its_verdict_while_one_finding_has_proof() -> None:
    findings = [
        {"severity": "high", "proof": 1, "summary": "a"},
        {"severity": "medium", "proof": 4, "summary": "b"},
    ]

    result = validate(payload("FAIL", findings), HEAD)

    assert result.verdict == "FAIL"
    assert result.validation is None


def test_a_fail_without_proof_becomes_a_pass() -> None:
    result = validate(payload("FAIL", [{"severity": "high", "proof": 1, "summary": "a"}]), HEAD)

    assert result.verdict == "PASS"
    assert result.validation is None
    assert (result.data or {})["reported_verdict"] == "FAIL"


def test_a_fail_without_proof_and_without_commands_stays_a_fail() -> None:
    data = payload("FAIL", [{"severity": "high", "proof": 1, "summary": "a"}])
    data["output"]["structured_output"]["commands"] = []

    assert validate(data, HEAD).verdict == "FAIL"


def test_a_result_with_an_outcome_keeps_its_verdict() -> None:
    finding = {"severity": "high", "proof": 1, "summary": "a"}
    result = validate(payload("FAIL", [finding], outcome="not_reproduced"), HEAD)

    assert result.verdict == "FAIL"
    assert result.validation is None
    assert (result.data or {})["findings"][0]["severity"] == "low"


@pytest.mark.parametrize(
    ("verdict", "outcome"),
    [("PASS", "reproduced"), ("PASS", "fixed"), ("FAIL", "not_fixed"), ("FAIL", "blocked")],
)
def test_an_outcome_goes_with_its_verdict(verdict: str, outcome: str) -> None:
    finding = [] if verdict == "PASS" else [{"severity": "high", "proof": 5, "summary": "a"}]

    assert validate(payload(verdict, finding, outcome=outcome), HEAD).validation is None


def test_an_outcome_against_its_verdict_breaks_the_contract() -> None:
    result = validate(payload("FAIL", [], outcome="reproduced"), HEAD)

    assert result.validation == "outcome reproduced does not go with verdict FAIL"


def test_a_fail_with_only_pre_existing_findings_becomes_a_pass() -> None:
    finding = {"severity": "high", "proof": 4, "summary": "a", "pre_existing": True}

    result = validate(payload("FAIL", [finding]), HEAD)

    assert result.verdict == "PASS"
    assert result.validation is None
    assert (result.data or {})["reported_verdict"] == "FAIL"


def test_a_fail_keeps_its_verdict_while_one_finding_is_new() -> None:
    findings = [
        {"severity": "high", "proof": 4, "summary": "a", "pre_existing": True},
        {"severity": "medium", "proof": 2, "summary": "b", "pre_existing": False},
    ]

    assert validate(payload("FAIL", findings), HEAD).verdict == "FAIL"


def test_a_pass_can_have_a_pre_existing_finding() -> None:
    finding = {"severity": "high", "proof": 4, "summary": "a", "pre_existing": True}

    result = validate(payload("PASS", [finding]), HEAD)

    assert result.verdict == "PASS"
    assert result.validation is None


def test_a_pass_cannot_have_a_new_high_finding() -> None:
    finding = {"severity": "high", "proof": 4, "summary": "a"}

    assert validate(payload("PASS", [finding]), HEAD).validation == (
        "a PASS cannot have a high or medium finding that the branch introduces"
    )


def criteria(*states: str) -> list[dict[str, str]]:
    return [
        {"criterion": f"c{i}", "state": state, "evidence": "e"} for i, state in enumerate(states)
    ]


@pytest.mark.parametrize(
    ("verdict", "outcome", "states"),
    [
        ("PASS", "met", ("met", "met")),
        ("FAIL", "not_met", ("not_met", "not_met")),
        ("FAIL", "partially_met", ("met", "not_met")),
        ("FAIL", "partially_met", ("met", "partial")),
        ("FAIL", "partially_met", ("met", "unverifiable")),
        ("FAIL", "partially_met", ("not_met", "unverifiable")),
    ],
)
def test_the_grade_of_the_criteria_goes_with_the_outcome(
    verdict: str, outcome: str, states: tuple[str, ...]
) -> None:
    finding = [] if verdict == "PASS" else [{"severity": "high", "proof": 5, "summary": "a"}]
    data = payload(verdict, finding, outcome=outcome, criteria=criteria(*states))

    result = validate(data, HEAD)

    assert result.validation is None
    assert result.verdict == verdict


def test_an_outcome_against_the_criteria_breaks_the_contract() -> None:
    data = payload("PASS", [], outcome="met", criteria=criteria("met", "unverifiable"))

    assert validate(data, HEAD).validation == (
        "outcome met does not go with the criteria, which give partially_met"
    )


def test_a_grade_without_criteria_breaks_the_contract() -> None:
    finding = [{"severity": "high", "proof": 5, "summary": "a"}]

    assert validate(payload("FAIL", finding, outcome="not_met"), HEAD).validation == (
        "outcome not_met needs the criteria"
    )


def test_only_a_checkpoint_with_an_outcome_gets_the_outcome_and_the_criteria() -> None:
    assert {"outcome", "criteria"} <= result_schema(True)["properties"].keys()
    assert result_schema(False)["properties"].keys() == {"verdict", "head", "commands", "findings"}
    assert result_schema(False)["additionalProperties"] is False


@pytest.mark.parametrize(
    ("output", "message"),
    [
        (
            {"is_error": True, "result": "You've hit your 5-hour limit"},
            "You've hit your 5-hour limit",
        ),
        (
            {"is_error": True, "result": "Claude AI usage limit reached|1764849600"},
            "Claude AI usage limit reached|1764849600",
        ),
        ({"is_error": True, "result": "Prompt is too long"}, None),
        ({"is_error": False, "result": "the limit of the page size"}, None),
        (None, None),
    ],
)
def test_a_usage_limit_is_only_an_error_that_names_the_limit(
    output: dict[str, Any] | None, message: str | None
) -> None:
    assert usage_limit({"exit_code": 1, "output": output}) == message
