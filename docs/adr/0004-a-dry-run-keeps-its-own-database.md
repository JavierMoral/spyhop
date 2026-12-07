# A dry run keeps its own database

## Context

`application.dry_run` is on by default, so the person can compare what Spyhop would do with the tickets that the person moved.

## Decision

A dry run uses `spyhop-dry-run.db`, and a live run uses `spyhop.db`.

## Consequences

When the person turns the dry run off, Spyhop never launches the entries that it only pretended to process.
