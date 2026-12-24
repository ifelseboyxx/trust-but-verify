# Agent instructions

## `agent-docs` · Skills, AGENTS.md and other text that agents follow

Review text that an agent loads and follows. This covers a `SKILL.md` and its references, `AGENTS.md`, `CLAUDE.md`, subagent files, and Host metadata such as `agents/openai.yaml`. Scripts in a skill folder belong to `code-review`.

Read as an agent that has only the loaded text. Judge its steps instead of carrying them out. Run all four checks on each document in scope.

1. **Loading.** Does it load when intended on every target Host? Compare its name, description and invocation settings with the intended trigger. Resolve its links from the installed location.
2. **Steps.** Does each step end in a condition the agent can observe? Check hardest before an irreversible step.
3. **Placement.** Do the steps contain every rule that all runs need? Does each link to a reference say when to open it?
4. **Agreement.** Do repeated rules, commands and fields match each other and the scripts, CI and configuration they describe?

**Exit criterion**. In `Review evidence`, give the result of the four checks for each document with `path:line`. Treat wording preferences as `P3`. How often an agent loads a document or skips a step needs recorded runs. Mark that `Uncovered` only when the request asks about it.
