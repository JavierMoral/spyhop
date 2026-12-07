"""A fake `orca-ide` CLI for a verify world.

It answers the commands that Spyhop sends, in the JSON shape of Orca, and
keeps its state in a JSON file of the world. It creates and removes real Git
worktrees. A terminal is only a record: nothing runs in it, and the text that
Spyhop sends to it goes to the log of the calls. That log shows what the
supervisor session gets.

The world starts it through a shell wrapper, because Spyhop refuses an
`orca-ide` with a Python shebang. Usage: fake_orca.py <world orca dir> ARGS.
"""

import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# The options that take no value.

FLAGS = {"--json", "--no-parent", "--all", "--enter", "--unread"}


class OrcaFailure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def main(directory: Path, arguments: list[str]) -> int:
    words, options = parse(arguments)

    with (directory / "state.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        state = json.loads((directory / "state.json").read_text())

        try:
            result = answer(state, words, options)
            payload: dict[str, Any] = {"ok": True, "result": result}
        except OrcaFailure as failure:
            payload = {"ok": False, "error": {"code": failure.code, "message": str(failure)}}

        (directory / "state.json").write_text(json.dumps(state, indent=2))

        with (directory / "calls.jsonl").open("a") as calls:
            calls.write(
                json.dumps(
                    {"at": time.time(), "words": words, "options": options, "ok": payload["ok"]}
                )
                + "\n"
            )

    print(json.dumps(payload))

    return 0 if payload["ok"] else 1


def parse(arguments: list[str]) -> tuple[list[str], dict[str, Any]]:
    words: list[str] = []
    options: dict[str, Any] = {}
    index = 0

    while index < len(arguments):
        argument = arguments[index]

        if argument in FLAGS:
            options[argument[2:]] = True
        elif argument.startswith("--"):
            options[argument[2:]] = arguments[index + 1]
            index += 1
        else:
            words.append(argument)

        index += 1

    return words, options


def answer(state: dict[str, Any], words: list[str], options: dict[str, Any]) -> dict[str, Any]:
    command = " ".join(words[:2])

    if command == "status":
        return {
            "app": {"running": True},
            "runtime": {"state": "ready", "reachable": True, "appVersion": "fake"},
        }

    if command == "repo show":
        repository = state["repos"].get(selector_value(options["repo"], "path"))

        if repository is None:
            raise OrcaFailure("selector_not_found", f"no repository {options['repo']}")

        return {"repo": repository}

    if command == "reference find":
        key = words[2]
        matches = [
            {
                "reference": {"identifier": key},
                "workspace": {"id": worktree["id"], "kind": "worktree", "archived": False},
            }
            for worktree in state["worktrees"].values()
            if key in worktree["references"]
        ]

        return {"matches": matches}

    if command == "reference add":
        find_worktree(state, options["worktree"])["references"].append(words[2])

        return {}

    if command == "worktree show":
        return {"worktree": find_worktree(state, options["worktree"])}

    if command == "worktree create":
        return {"worktree": create_worktree(state, options)}

    if command == "worktree set":
        worktree = find_worktree(state, options["worktree"])

        for option, field in (
            ("display-name", "displayName"),
            ("comment", "comment"),
            ("workspace-status", "workspaceStatus"),
        ):
            if option in options:
                worktree[field] = options[option]

        if options.get("unread"):
            worktree["isUnread"] = True

        return {}

    if command == "worktree rm":
        return remove_worktree(state, find_worktree(state, options["worktree"]))

    if command == "terminal create":
        return {"terminal": create_terminal(state, options)}

    if command == "terminal list":
        worktree = find_worktree(state, options["worktree"])

        return {
            "terminals": [
                {**terminal, "writable": True, "orphaned": False}
                for terminal in state["terminals"].values()
                if terminal["worktree"] == worktree["id"] and terminal["open"]
            ]
        }

    if command == "terminal send":
        terminal = state["terminals"].get(options["terminal"])

        if terminal is None or not terminal["open"]:
            raise OrcaFailure("terminal_not_writable", f"terminal {options['terminal']} is closed")

        return {}

    if command == "terminal close":
        return {"closed": close_terminals(state, options)}

    raise OrcaFailure("invalid_argument", f"the fake Orca does not know `{command}`")


def selector_value(selector: str, kind: str) -> str:
    prefix = f"{kind}:"

    if not selector.startswith(prefix):
        raise OrcaFailure("invalid_argument", f"expected a {kind} selector, got {selector}")

    return selector.removeprefix(prefix)


def find_worktree(state: dict[str, Any], selector: str) -> dict[str, Any]:
    for worktree in state["worktrees"].values():
        if selector in (f"id:{worktree['id']}", f"path:{worktree['path']}"):
            return dict_value(worktree)

    raise OrcaFailure("selector_not_found", f"no worktree matches {selector}")


def dict_value(value: Any) -> dict[str, Any]:
    assert isinstance(value, dict)

    return value


def create_worktree(state: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
    repository_path = selector_value(options["repo"], "path")
    repository = state["repos"].get(repository_path)

    if repository is None:
        raise OrcaFailure("selector_not_found", f"no repository {options['repo']}")

    name = options["name"]
    base = options["base-branch"]
    path = Path(repository["worktreeBasePath"]) / name

    # Orca names the branch after the worktree, and checks out a branch of
    # that name again when it exists.

    if git(repository_path, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}").returncode:
        start = base if has_ref(repository_path, f"refs/heads/{base}") else f"origin/{base}"
        added = git(repository_path, "worktree", "add", "-b", name, str(path), start)
    else:
        added = git(repository_path, "worktree", "add", str(path), name)

    if added.returncode:
        raise OrcaFailure("runtime_error", added.stderr.strip())

    worktree = {
        "id": f"{repository['id']}::{path}",
        "path": str(path),
        "branch": f"refs/heads/{name}",
        "baseRef": base,
        "displayName": name,
        "comment": "",
        "isUnread": False,
        "workspaceStatus": "in-progress",
        "references": [options["reference"]],
        "repository": repository_path,
    }
    state["worktrees"][worktree["id"]] = worktree

    return worktree


def remove_worktree(state: dict[str, Any], worktree: dict[str, Any]) -> dict[str, Any]:
    """Refuses a worktree with changes, as Orca does. Deletes the branch only
    when it is merged."""

    changes = git(worktree["path"], "status", "--porcelain").stdout.strip()

    if changes:
        raise OrcaFailure("runtime_error", f"the worktree has changes:\n{changes}")

    repository = worktree["repository"]
    removed = git(repository, "worktree", "remove", worktree["path"])

    if removed.returncode:
        raise OrcaFailure("runtime_error", removed.stderr.strip())

    del state["worktrees"][worktree["id"]]

    branch = worktree["branch"].removeprefix("refs/heads/")

    if git(repository, "branch", "-d", branch).returncode == 0:
        return {"removed": True}

    head = git(repository, "rev-parse", branch).stdout.strip()

    return {"removed": True, "preservedBranch": {"branchName": branch, "head": head}}


def create_terminal(state: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
    worktree = find_worktree(state, options["worktree"])
    number = len(state["terminals"]) + 1
    terminal = {
        "handle": f"term_{number}",
        "tabId": f"tab{number}",
        "leafId": f"leaf{number}",
        "paneKey": f"tab{number}:leaf{number}",
        "title": options.get("title"),
        "command": options.get("command"),
        "worktree": worktree["id"],
        "open": True,
    }
    state["terminals"][terminal["handle"]] = terminal

    return terminal


def close_terminals(state: dict[str, Any], options: dict[str, Any]) -> int:
    if "terminal" in options:
        handles = [options["terminal"]]
    else:
        worktree_id = find_worktree(state, options["worktree"])["id"]
        handles = [
            handle
            for handle, terminal in state["terminals"].items()
            if terminal["worktree"] == worktree_id
        ]

    closed = 0

    for handle in handles:
        terminal = state["terminals"].get(handle)

        if terminal is not None and terminal["open"]:
            terminal["open"] = False
            closed += 1

    return closed


def has_ref(repository: str, ref: str) -> bool:
    return git(repository, "rev-parse", "--verify", "--quiet", ref).returncode == 0


def git(path: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", path, *arguments], capture_output=True, text=True, check=False
    )


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2:]))
