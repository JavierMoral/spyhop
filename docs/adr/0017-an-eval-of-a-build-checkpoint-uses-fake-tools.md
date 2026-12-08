# An eval of a build checkpoint uses fake tools

## Context

An eval runs a checkpoint on a small repository that holds only the files of the case. The `format`, `mutation`, `regressions` and `reproduce` checkpoints run tools of liferay-portal: Gradle, Ant or the portal bundle. These tools do not exist in the small repository, so these checkpoints had no evals.

## Decision

The cases of a checkpoint can give fake tools. A file in `shared/`, such as `gradlew`, goes into the repository of the case. The `bin/` directory of the cases comes first in the PATH of the agent, for a tool such as `ant`. A fake tool is small and deterministic: it gives the same output for the same files.

After each run, the eval also makes sure that the agent did not move HEAD, because these checkpoints change and restore the worktree.

The first fake tools are for `format`: a formatter that removes the spaces at the end of a line and reports a line with `System.out`, as `gradlew formatSource` and `ant format-source-current-branch`.

## Consequences

- An eval of a build checkpoint is cheap and fast, and it can run often.
- It tests the procedure and the judgment of the checkpoint: which commands it runs, how it reads their output, and if it restores the worktree. It does not test the real tools of liferay-portal.
- The behavior of a fake tool must follow the behavior of the real tool that the checkpoint expects. When the real tool changes, the fake tool must change too.
- A checkpoint case can have no ticket. Then the run gets no `CLAUDE-TASK.md`.
- Cases on a real liferay-portal worktree, made from the steps of real runs, can test the real tools later. They are slower and more expensive.
