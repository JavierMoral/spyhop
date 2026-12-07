# Steps run in systemd user units

## Context

A turn of an agent or a checkpoint can run for hours. A restart of the daemon, for example after an upgrade, must not stop it, and two instances of a step must never run at the same time. A restart of the machine stops the step, so the step must start again.

## Decision

Spyhop starts each step with `systemd-run --user` in its own unit, outside the control group of the daemon. The unit runs `spyhop steps exec`, which writes the result to an output file and its log next to it.

- The unit name is fixed per step (`spyhop-checkpoint-<run id>-<step id>`), so a second start of the same unit does nothing.
- `spyhop steps exec` does nothing when the result exists or when another instance holds the lock of the result file.
- A unit that stops without a result does not wait for the timeout. When the unit started in an earlier boot of the machine, the restart of the machine stopped it, and the step starts again.

## Consequences

- systemd starts a unit with the environment of the user manager, not of the daemon (see ADR 0013).
- `systemctl --user stop` of a unit stops all the processes of the step.
