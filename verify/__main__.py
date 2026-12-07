"""Verify Spyhop end to end in an isolated world. See .claude/skills/verify.

python -m verify basic [WORLD]        run the basic scenario, then the ledger
python -m verify world                create a world and print its id
python -m verify start|stop WORLD     start or stop its fake JIRA and daemon
python -m verify ticket WORLD KEY SUMMARY DESCRIPTION
python -m verify move WORLD KEY STATUS
python -m verify sh WORLD COMMAND...  run a command with the environment of the world
python -m verify ledger WORLD         what the runs left behind; exit 1 on a leak
python -m verify cleanup WORLD|--all  remove the world and what it left behind
"""

import shutil
import subprocess
import sys
from pathlib import Path

from verify import ledger, scenarios, world


def main(arguments: list[str]) -> int:
    if not arguments or arguments[0] in ("-h", "--help"):
        print(__doc__)

        return 0 if arguments else 2

    verb, rest = arguments[0], arguments[1:]

    if verb == "world":
        print(world.create())

        return 0

    if verb == "basic":
        return basic(rest[0] if rest else world.create())

    if verb == "cleanup" and rest == ["--all"]:
        for directory in sorted(world.root().glob("*/world.json")):
            cleanup(directory.parent)

        return 0

    if not rest:
        print(f"{verb} needs a world id", file=sys.stderr)

        return 2

    directory = world.world_dir(rest[0])

    if verb == "start":
        world.start(directory)
    elif verb == "stop":
        world.stop(directory)
    elif verb == "ticket":
        world.add_ticket(directory, rest[1], rest[2], rest[3])
    elif verb == "move":
        world.move_ticket(directory, rest[1], rest[2])
    elif verb == "sh":
        return subprocess.run(rest[1:], cwd=directory, env=world.environment(directory)).returncode
    elif verb == "ledger":
        return write_ledger(directory)
    elif verb == "cleanup":
        cleanup(directory)
    else:
        print(f"unknown verb {verb}\n{__doc__}", file=sys.stderr)

        return 2

    return 0


def basic(world_id: str) -> int:
    directory = world.world_dir(world_id)

    print(f"[verify] world {world_id} in {directory}", file=sys.stderr)

    try:
        evidence = scenarios.basic(directory)
        verdict = "VERIFIED"
    except Exception as failure:
        evidence = [f"{type(failure).__name__}: {failure}", f"see {directory / 'logs'}"]
        verdict = "FAILED"

    # The ledger reports a process that did not stop.

    try:
        world.stop(directory)
    except TimeoutError as failure:
        evidence.append(str(failure))

    leaks = write_ledger(directory)

    print(f"{verdict}: basic scenario in world {world_id}")

    for line in evidence:
        print(f"  - {line}")

    return 1 if verdict == "FAILED" or leaks else 0


def write_ledger(directory: Path) -> int:
    built = ledger.build(directory)
    path = ledger.write(directory, built)

    print(path.read_text())

    return 1 if built.leaks else 0


def cleanup(directory: Path) -> None:
    """Stops the processes and the units of the world, and removes its
    worktrees, its Claude transcripts and its directory. Nothing else."""

    world.stop(directory)

    for row in world.query(directory, "SELECT unit FROM step_runs WHERE unit IS NOT NULL"):
        subprocess.run(
            ["systemctl", "--user", "stop", row["unit"]], capture_output=True, check=False
        )

    for transcript in ledger.transcripts(directory):
        shutil.rmtree(transcript)

    shutil.rmtree(directory)
    print(f"removed {directory}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
