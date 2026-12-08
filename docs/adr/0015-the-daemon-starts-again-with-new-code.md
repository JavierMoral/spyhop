# The daemon starts again with new code

## Context

Spyhop reads its templates and its agents from disk each time it uses them, but its Python code stays the code of the start of the daemon. With an editable install, a commit changes the templates and the agents at once, and the code only at the next restart of the daemon. Two runs failed because of this: the template `task.md` used a `team` value that the old code did not give, and a new input of a checkpoint was not valid for the old code.

## Decision

At the end of each cycle, the daemon compares the modification times of its Python files with the times at its start. When they changed, and no file changed for 60 seconds, the daemon runs `spyhop --help` with the new code. When that works, the daemon stops its cycle and replaces its process with the new code (`os.execv`), with the same arguments. When it does not work, the old code runs, the log says so once, and the daemon checks again only after the next change.

## Consequences

- The units of the steps run outside the daemon, so they do not stop. The new daemon reads the runs from the database, as after any restart.
- systemd sees the same process, so the restart does not count against the start limit of the service.
- A change of the code that `spyhop --help` does not find, for example an error in a module that only a cycle loads, can still stop the daemon. Then systemd starts it again, as before this decision.

## Considered alternatives

- Stop the daemon and let `Restart=always` of systemd start it: rejected, because `spyhop run` in the foreground would then stop.
