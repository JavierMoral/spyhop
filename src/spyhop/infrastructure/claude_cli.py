"""Runs Claude Code in print mode (`claude -p`) and reads its stream."""

import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any


def run_agent(
    agent: str | None,
    prompt: str,
    schema: dict[str, Any],
    root: Path,
    transcript: Path | None = None,
    options: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
) -> tuple[int, dict[str, object] | None]:
    """Runs ``agent``, or the main agent when it is None, with ``prompt`` in
    ``root`` and shows its steps. ``options`` go to claude as they are, and
    ``env`` adds to its environment.
    Returns the exit code of claude and its last result event, which holds
    the JSON object of ``schema``: background subagents can give an earlier
    result event before the end. With ``transcript``, appends each event of
    the stream to that file, so a step that starts again keeps the events of
    its earlier start."""

    command = [
        "claude",
        "-p",
        prompt,
        *(["--agent", agent] if agent else []),
        *options,
        "--verbose",
        "--output-format",
        "stream-json",
        "--json-schema",
        json.dumps(schema),
        "--dangerously-skip-permissions",
    ]
    result: dict[str, object] | None = None

    try:
        process = subprocess.Popen(
            command,
            cwd=root,
            env={**os.environ, **env} if env else None,
            stdout=subprocess.PIPE,
            text=True,
        )
    except OSError as error:
        print(f"Cannot run claude: {error}", file=sys.stderr, flush=True)

        return 127, None

    assert process.stdout is not None

    with transcript.open("a") if transcript else nullcontext() as log:
        for line in process.stdout:
            if log is not None:
                log.write(line)

            try:
                event = json.loads(line)
            except ValueError:
                continue

            if not isinstance(event, dict):
                continue

            if event.get("type") == "result":
                result = event
            elif event.get("type") == "assistant":
                for content in (event.get("message") or {}).get("content") or []:
                    if not isinstance(content, dict):
                        continue

                    if (
                        content.get("type") == "tool_use"
                        and content.get("name") != "StructuredOutput"
                    ):
                        detail = json.dumps(content.get("input"))[:200]

                        print(f"> {content.get('name')}: {detail}", flush=True)
                    elif content.get("type") == "text":
                        print(content.get("text", ""), flush=True)

    return process.wait(), result
