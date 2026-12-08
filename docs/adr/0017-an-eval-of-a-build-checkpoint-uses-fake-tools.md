# An eval of a build checkpoint uses fake tools

## Context

An eval runs a checkpoint on a small repository that holds only the files of the case. The `format`, `mutation`, `regressions` and `reproduce` checkpoints run tools of liferay-portal: Gradle, Ant or the portal bundle. These tools do not exist in the small repository, so these checkpoints had no evals.

## Decision

The cases of a checkpoint can give fake tools. A file in `shared/`, such as `gradlew`, goes into the repository of the case. The `bin/` directory of the cases comes first in the PATH of the agent, for a tool such as `ant`. A fake tool is small and deterministic: it gives the same output for the same files.

After each run, the eval also makes sure that the agent did not move HEAD, because these checkpoints change and restore the worktree.

The first fake tools are for `format`: a formatter that removes the spaces at the end of a line and reports a line with `System.out`, as `gradlew formatSource` and `ant format-source-current-branch`.

The `mutation` and `regressions` checkpoints share a fake `gradlew test` in `evals/tools/java-tests/`. It compiles the module with `javac` and a small copy of JUnit 4, and runs its tests with the output of Gradle. Their cases have a `bin/` link to that directory.

The `reproduce` checkpoint gets a fake bundle: `bundle start` creates `../bundles` from the commit at HEAD and starts a fake portal, and `gradlew deploy` compiles a module into it. The portal gives the friendly URL of a new page with the deployed class, so a revert of the production files has an effect only after a deploy. The portal stops when its bundle directory is removed. A case gives the expected `outcome` of the checkpoint, for example `blocked`.

Cases in the repository have invented tickets in the `tickets/` directory of the agent, because the tickets of `<evals dir>/tickets` are private.

## Consequences

- An eval of a build checkpoint is cheap and fast, and it can run often.
- It tests the procedure and the judgment of the checkpoint: which commands it runs, how it reads their output, and if it restores the worktree. It does not test the real tools of liferay-portal.
- The behavior of a fake tool must follow the behavior of the real tool that the checkpoint expects. When the real tool changes, the fake tool must change too.
- A checkpoint case can have no ticket. Then the run gets no `CLAUDE-TASK.md`.
- The evals of `mutation` and `regressions` need `javac` and `java` in the PATH. They cannot run integration tests or a deploy. The fake portal of `reproduce` has only the Site Pages of the guest site.
- Cases on a real liferay-portal worktree, made from the steps of real runs, can test the real tools later. They are slower and more expensive.
