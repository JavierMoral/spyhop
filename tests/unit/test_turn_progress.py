"""The progress of a headless turn, from its log."""

from pathlib import Path

from spyhop.application.turn_progress import read_progress, repeated_call


def test_each_summary_reads_what_is_new_and_leaves_a_line_in_progress(tmp_path: Path) -> None:
    log = tmp_path / "turn.log"

    log.write_text(
        "Step implement (start s-1) in /wt\n"
        "Empiezo leyendo el plan.\n"
        '> Read: {"file_path": "CLAUDE-PLAN.md"}\n'
        '> Bash: {"command": "./gradlew test"}\n'
        "Test 1 en verde.\n"
        '> Bash: {"command": "ls -l'
    )

    first = read_progress(log, 0)

    assert (first.calls, first.last_call, first.last_text) == (
        2,
        'Bash: {"command": "./gradlew test"}',
        "Test 1 en verde.",
    )

    with log.open("a") as file:
        file.write('a build"}\n')

    second = read_progress(log, first.offset)

    assert (second.calls, second.last_call, second.last_text) == (
        1,
        'Bash: {"command": "ls -la build"}',
        None,
    )
    assert read_progress(log, second.offset).calls == 0
    assert read_progress(tmp_path / "missing.log", 0).calls == 0


def test_repeated_call_counts_the_same_last_call_at_the_end_of_the_log(tmp_path: Path) -> None:
    log = tmp_path / "turn.log"
    read = '> Read: {"file_path": "App.java"}\n'

    log.write_text('> Bash: {"command": "ls"}\n' + read + "Lo leo otra vez.\n" + read + read)

    assert repeated_call(log) == (3, 'Read: {"file_path": "App.java"}')

    with log.open("a") as file:
        file.write('> Bash: {"command": "ls"}\n')

    assert repeated_call(log) == (1, 'Bash: {"command": "ls"}')
    assert repeated_call(tmp_path / "missing.log") == (0, None)
