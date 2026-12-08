"""The result of a checkpoint and the files that Spyhop writes from it: the
JSON contract that `claude -p` follows, the report of each checkpoint and the
table of the verdicts in the worktree."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from spyhop.application.checkpoint_planner import AGENT_PREFIX
from spyhop.application.checkpoint_verdicts import VERDICTS_FILE
from spyhop.domain.models import StepRun

REPORT_FILE = "CLAUDE-CHECKPOINT-{name}.md"

_SEVERITIES = ("high", "medium", "low")

# The proof of a finding, from weak to strong: 1 the agent says so, 2 it
# points at a file:line, 3 it follows the failure step by step, 4 it ran a
# command that shows the failure, 5 it saw the failure in the running portal.
# A high finding needs proof 3, and a medium finding proof 2. A finding with
# less proof goes down to the severity that its proof supports.
_MIN_PROOF = {"high": 3, "medium": 2}

# What a checkpoint that runs the steps of the ticket saw. ``blocked``: the
# environment could not run the steps, for example the bundle did not start.
# ``met``, ``partially_met`` and ``not_met``: the grade of the acceptance
# criteria, which the ``criteria`` of the result give.
OUTCOMES = (
    "reproduced",
    "not_reproduced",
    "fixed",
    "not_fixed",
    "met",
    "partially_met",
    "not_met",
    "blocked",
)
_PASS_OUTCOMES = ("reproduced", "fixed", "met")
_GRADES = ("met", "partially_met", "not_met")

# The state of one acceptance criterion. ``unverifiable`` counts as
# ``partial`` in the grade.
CRITERION_STATES = ("met", "partial", "not_met", "unverifiable")

# A finding with ``pre_existing: true`` describes a defect that is already in
# BASE and that the ticket does not ask to fix. It does not make the
# checkpoint fail, and the fix round does not change it.

# The JSON object that each checkpoint gives, as `claude --json-schema` takes it.
# Only a checkpoint with ``outcome: true`` in its frontmatter gets ``outcome``
# and ``criteria``: see result_schema.
RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "head", "commands", "findings"],
    "properties": {
        "verdict": {"enum": ["PASS", "FAIL"]},
        "outcome": {"enum": list(OUTCOMES)},
        "head": {"type": "string"},
        "criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["criterion", "state", "evidence"],
                "properties": {
                    "criterion": {"type": "string"},
                    "state": {"enum": list(CRITERION_STATES)},
                    "evidence": {"type": "string"},
                },
            },
        },
        "commands": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["command", "result"],
                "properties": {"command": {"type": "string"}, "result": {"type": "string"}},
            },
        },
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["severity", "proof", "summary"],
                "properties": {
                    "severity": {"enum": list(_SEVERITIES)},
                    "proof": {"type": "integer", "minimum": 1, "maximum": 5},
                    "pre_existing": {"type": "boolean"},
                    "file": {"type": ["string", "null"]},
                    "line": {"type": ["integer", "null"]},
                    "summary": {"type": "string"},
                    "evidence": {"type": "string"},
                },
            },
        },
    },
}


@dataclass(frozen=True)
class CheckpointResult:
    verdict: Literal["PASS", "FAIL"]
    validation: str | None
    data: dict[str, Any] | None


def result_schema(outcome: bool) -> dict[str, Any]:
    """The schema of a checkpoint. Without ``outcome``, the schema has no
    ``outcome`` and no ``criteria``, so the agent cannot give them."""

    if outcome:
        return RESULT_SCHEMA

    properties = {
        key: value
        for key, value in RESULT_SCHEMA["properties"].items()
        if key not in ("outcome", "criteria")
    }

    return {**RESULT_SCHEMA, "properties": properties}


def read_output(output_file: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(output_file.read_text())
    except (OSError, ValueError):
        return None

    return payload if isinstance(payload, dict) else None


# The text of claude when a usage limit of the account stops the session, for
# example "You've hit your 5-hour limit · resets 1pm (Europe/Madrid)".
_USAGE_LIMIT = re.compile(r"hit your .*limit|usage limit", re.IGNORECASE)


def usage_limit(payload: dict[str, Any] | None) -> str | None:
    """The message of claude when a usage limit stopped the step, or None."""

    output = (payload or {}).get("output")

    if not isinstance(output, dict) or not output.get("is_error"):
        return None

    message = str(output.get("result") or "")

    return message if _USAGE_LIMIT.search(message) else None


def validate(payload: dict[str, Any] | None, expected_head: str) -> CheckpointResult:
    """The verdict of a checkpoint. A result that does not follow the
    contract is a FAIL, with the reason in ``validation``."""

    if payload is None:
        return CheckpointResult("FAIL", "the result file is not valid JSON", None)

    output = payload.get("output")

    if not isinstance(output, dict):
        return CheckpointResult(
            "FAIL", f"claude exited with {payload.get('exit_code')} without a result", None
        )

    if output.get("is_error"):
        return CheckpointResult(
            "FAIL", f"claude ended with an error: {output.get('subtype')}", None
        )

    data = structured_data(output)

    if not isinstance(data, dict):
        return CheckpointResult("FAIL", "the result has no JSON object", None)

    data = _weigh_proof(data)
    problem = _contract_problem(data, expected_head)

    if problem:
        return CheckpointResult("FAIL", problem, data)

    return CheckpointResult(data["verdict"], None, data)


def _contract_problem(data: dict[str, Any], expected_head: str) -> str | None:
    for key in ("verdict", "head", "commands", "findings"):
        if key not in data:
            return f"the result has no {key}"

    if data["verdict"] not in ("PASS", "FAIL"):
        return f"verdict {data['verdict']!r} is not PASS or FAIL"

    if data["head"] != expected_head:
        return f"head {data['head']!r} is not the HEAD of the stage {expected_head}"

    if not isinstance(data["commands"], list) or not isinstance(data["findings"], list):
        return "commands and findings must be lists"

    outcome = data.get("outcome")

    if outcome is not None and outcome not in OUTCOMES:
        return f"outcome {outcome!r} is not one of {', '.join(OUTCOMES)}"

    if outcome is not None and (data["verdict"] == "PASS") != (outcome in _PASS_OUTCOMES):
        return f"outcome {outcome} does not go with verdict {data['verdict']}"

    if outcome in _GRADES:
        criteria = data.get("criteria")

        if not isinstance(criteria, list) or not criteria:
            return f"outcome {outcome} needs the criteria"

        if any(
            not isinstance(criterion, dict) or criterion.get("state") not in CRITERION_STATES
            for criterion in criteria
        ):
            return f"each criterion needs a state: {', '.join(CRITERION_STATES)}"

        grade = _grade([criterion["state"] for criterion in criteria])

        if outcome != grade:
            return f"outcome {outcome} does not go with the criteria, which give {grade}"

    if data["verdict"] == "PASS" and not data["commands"]:
        return "a PASS needs commands as evidence"

    if data["verdict"] == "PASS" and any(blocks(finding) for finding in data["findings"]):
        return "a PASS cannot have a high or medium finding that the branch introduces"

    return None


def _grade(states: list[str]) -> str:
    if all(state == "met" for state in states):
        return "met"

    if all(state == "not_met" for state in states):
        return "not_met"

    return "partially_met"


def _weigh_proof(data: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``data`` where each finding without the proof that its
    severity needs goes down to the severity that its proof supports, and
    keeps the severity of the agent in ``reported_severity``. A finding
    without proof keeps its severity. A FAIL without an outcome whose high
    and medium findings all go down or are pre-existing becomes a PASS, with
    the verdict of the agent in ``reported_verdict``."""

    findings = data.get("findings")

    if not isinstance(findings, list):
        return data

    weighed = []
    lowered = False

    for finding in findings:
        if isinstance(finding, dict):
            severity = _supported_severity(finding)

            if severity != finding.get("severity"):
                finding = {
                    **finding,
                    "severity": severity,
                    "reported_severity": finding["severity"],
                }
                lowered = True

        weighed.append(finding)

    data = {**data, "findings": weighed}

    pre_existing = any(
        isinstance(finding, dict)
        and finding.get("severity") in _MIN_PROOF
        and finding.get("pre_existing") is True
        for finding in weighed
    )

    if (
        (lowered or pre_existing)
        and data.get("verdict") == "FAIL"
        and data.get("outcome") is None
        and data.get("commands")
        and not any(blocks(finding) for finding in weighed)
    ):
        data = {**data, "verdict": "PASS", "reported_verdict": "FAIL"}

    return data


def blocks(finding: Any) -> bool:
    """Whether a finding makes a checkpoint fail: a high or medium finding
    that is not pre-existing."""

    return (
        isinstance(finding, dict)
        and finding.get("severity") in _MIN_PROOF
        and finding.get("pre_existing") is not True
    )


def _supported_severity(finding: dict[str, Any]) -> Any:
    severity = finding.get("severity")
    proof = finding.get("proof")

    if not isinstance(proof, int) or isinstance(proof, bool) or severity not in _MIN_PROOF:
        return severity

    for candidate in _SEVERITIES[_SEVERITIES.index(severity) :]:
        if proof >= _MIN_PROOF.get(candidate, 1):
            return candidate

    return severity


def structured_data(output: dict[str, Any]) -> Any:
    """The JSON object of the result event of claude: its structured output,
    or the JSON of its text answer when the agent wrote the object as text."""

    data = output.get("structured_output")

    if data is None:
        data = _json_object(str(output.get("result") or ""))

    return data


def _json_object(text: str) -> Any:
    """The JSON object of a text answer, also inside a code fence after
    other text."""

    text = text.strip()
    fence = text.rfind("```json")

    if fence >= 0:
        text = text[fence:]

    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]

    try:
        return json.loads(text)
    except ValueError:
        return None


def append_report(root: Path, row: StepRun, result: CheckpointResult, now: datetime) -> None:
    data = result.data or {}
    lines = [
        f"## {now.astimezone():%Y-%m-%d %H:%M}, phase {row.phase}, round {row.round}: "
        f"{result.verdict}",
        "",
        f"- Agent: {AGENT_PREFIX}{row.name}. Inputs: {row.inputs}.",
        f"- Validation: {result.validation or 'OK'}.",
    ]

    if data.get("outcome"):
        lines.append(f"- Outcome: {data['outcome']}.")

    if data.get("reported_verdict"):
        lines.append(
            f"- The agent gave {data['reported_verdict']}, but each high or medium finding "
            "is pre-existing or does not have the proof that its severity needs."
        )

    criteria = [
        criterion for criterion in data.get("criteria") or [] if isinstance(criterion, dict)
    ]

    if criteria:
        lines += ["", "### Acceptance criteria", ""]

        for number, criterion in enumerate(criteria, 1):
            lines.append(
                f"{number}. **{criterion.get('state', '')}**: {criterion.get('criterion', '')}"
            )

            if criterion.get("evidence"):
                lines.append(f"   Evidence: {criterion['evidence']}")

    lines += [
        "",
        "### Commands",
        "",
    ]

    for command in data.get("commands") or []:
        if isinstance(command, dict):
            lines.append(f"- `{command.get('command', '')}`: {command.get('result', '')}")

    lines += ["", "### Findings", ""]

    for number, finding in enumerate(data.get("findings") or [], 1):
        if not isinstance(finding, dict):
            continue

        location = finding.get("file") or ""

        if finding.get("line") is not None:
            location += f":{finding['line']}"

        proof = f"proof {finding['proof']}" if finding.get("proof") is not None else ""

        if finding.get("reported_severity"):
            proof += f", given as {finding['reported_severity']}"

        if finding.get("pre_existing") is True:
            proof += ", pre-existing" if proof else "pre-existing"

        lines.append(
            f"{number}. **{finding.get('severity', '')}**"
            + (f" ({proof})" if proof else "")
            + f" `{location}`: {finding.get('summary', '')}"
        )

        if finding.get("evidence"):
            lines.append(f"   Evidence: {finding['evidence']}")

    report = root / REPORT_FILE.format(name=row.name)
    existing = report.read_text() if report.is_file() else f"# Checkpoint {row.name}\n"

    report.write_text(existing.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n")


def write_verdicts(root: Path, checkpoints: Sequence[str], latest: dict[str, StepRun]) -> None:
    lines = [
        "# Checkpoints",
        "",
        "Spyhop writes this file. Do not edit it.",
        "",
        "| Checkpoint | Verdict | Inputs | Round | Report |",
        "| --- | --- | --- | --- | --- |",
    ]

    for name in checkpoints:
        row = latest.get(name)

        if row is not None:
            lines.append(
                f"| {name} | {row.verdict} | {row.inputs} | {row.round} | "
                f"{REPORT_FILE.format(name=name)} |"
            )

    (root / VERDICTS_FILE).write_text("\n".join(lines) + "\n")
