Check [GLOSSARY.md](./GLOSSARY.md) for the terms of Spyhop, and [docs/adr/](./docs/adr/) for its decisions and their reasons. Use the terms of the glossary in code, comments and docs.

When a change adds or renames a term, or changes its meaning, update GLOSSARY.md. When a change makes a decision that a later reader needs, or changes one, add or update an ADR: a short file `docs/adr/NNNN-<decision>.md` with the context, the decision, the consequences, and the alternatives that were rejected when they are known. Do not invent a reason or an alternative: write only what the code, the history or the person gives.

Before you finish a change, run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy`. When the change touches the launch of a run, the worktrees, the units, the turns or the cleanup, also run the `verify` skill.
