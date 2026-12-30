# Security Policy

## Trust Boundaries

`trust-but-verify` is a local review skill that runs directly in single-agent Local mode or spawns external Reviewer CLIs in Multi-agent mode. Understand the exact boundaries before using it:

1. **External Reviewer CLIs invoked**:
   - Official adapters: `codex`, `claude`, `opencode`, `agy`, `grok`, `kimi`.
   - Experimental `codebuddy` restricts built-in tools to `Read`, `Grep` and `Glob` for each invocation. The runner rejects reported permission denials and tool calls outside that set. The startup catalog can list additional tools.
   - Experimental `traecli` requires the CLI to report a read-only sandbox and approval policy `never` on both initial and resumed turns. The runner disables hooks, plugins, subagents, automatic skill MCP installation and web search. It skips user configuration and execution rules, passes the selected model and effort explicitly when known, and accepts only the final message file as evidence.
   - Experimental `mcode` (prompt-only read-only guard upfront; cannot block writes before execution).
   - Each Reviewer runs with whatever authentication or credentials you already configured for that CLI on your machine; `trust-but-verify` stores zero API keys.
   - Before spawning child processes, the runner strips unrelated cloud and deploy tokens (all `AWS_*` variables, `GITHUB_TOKEN`, `GH_TOKEN`, `GITLAB_TOKEN`, `NPM_TOKEN`, `PYPI_TOKEN`, `DOCKER_PASSWORD`), dangerous Git override variables (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_EXTERNAL_DIFF`, `GIT_EXEC_PATH`, `GIT_CONFIG_PARAMETERS`, `GIT_SSH*`, etc.), plus peer single-vendor provider keys. As a multi-provider router, `opencode` keeps provider API keys while still dropping cloud, deploy, and dangerous Git override variables.
   - To forward plugin-registered models into `opencode --pure`, the adapter runs `opencode models <provider> --verbose` without `--pure` ahead of dispatch; users who want zero plugin loading during discovery should pass static models configured directly in `opencode.json` or use `--offline` on `probe`.
2. **What the SHA-256 Zero-write baseline proves**:
   - Before and after every review (`prepare` + `run` in Multi-agent mode, or `prepare` + `verify` in Local mode), `audit_runner.py` hashes Git `HEAD`, `git status --porcelain -uall`, staged and unstaged diffs, `git show-ref` (all branches and tags), direct disk bytes and mode bits of every tracked and untracked file (catching `skip-worktree`, `assume-unchanged`, and `core.fileMode=false` edits), and non-ignored empty directories. Outside Git repos, it hashes all covered files, permission modes, symlinks, and empty directories.
   - Any mutation or baseline capture failure fails closed with exit code `3` and halts Host-grounding immediately.
3. **What the Zero-write baseline does NOT prove**:
   - It compares start and end repository snapshots over covered files; it does **not** detect transient mid-run writes that were fully reverted before exit, nor does it cover `.gitignore`d untracked files and directories in Git repos, non-Git cache exclusions (`.git`, `node_modules`, `.venv`, `venv`, `.pytest_cache`, and `.DS_Store`), `.git/` internals outside refs (such as hooks or config), external symlink targets, files outside `<repo_root>`, or outbound network calls made by a Reviewer CLI itself.
   - CI tests the runner and mock adapters, not live third-party CLIs on your machine.
4. **Workspace isolation**:
   - Temporary files (`diff.patch`, Briefs, `jobs.json`, stream logs, cancellation FIFOs and results checkpoints) live strictly outside `<repo_root>` under `$TMPDIR/trust-but-verify-*` with an ownership marker (`.trust-but-verify-owner.json`). `cleanup` refuses paths outside `$TMPDIR`, symlinks, nested directories, or unmarked folders.
   - `run` also writes one progress file outside `$TMPDIR`, in `$AGENT_PROGRESS_DIR` or `${XDG_STATE_HOME:-~/.local/state}/agent-progress/`, with mode `0600`. It holds the project path, the Host's session ID, Batch titles, the current file name, search pattern or command, and a short failure reason. Known secret patterns are redacted, but an unusual one can slip through. Report bodies are never written there. The runner skips this file when the folder lies inside the reviewed repository, and a later run deletes files older than 24 hours.
   - Claude, CodeBuddy, agy, Kimi and OpenCode receive a separate attachment directory for each Cold invocation. The runner grants access to the assigned Brief and optional patch only through this directory and adds no new directory grant on resume. Existing CLI permissions and session state remain under the CLI’s control.
   - Claude, CodeBuddy, Kimi and OpenCode reject a round when the runner truncates its JSONL stream. Dropped events can hide a denial or error even when the visible report looks complete.
   - When Codex or TRAE CLI lacks shell access, the runner can send numbered working-tree excerpts and related source matches alongside the patch. Automatic excerpts skip hidden paths, links, binary files and Git-ignored untracked files. For a whole-repository TRAE CLI Cold review, a filtered list of Git-visible paths shares the 96 KiB evidence budget. A `security` Batch with explicit `targets` receives its assigned paths instead. The runner asks TRAE CLI to use native `Read` for additional named files. The CLI enforces its own read permissions.
   - Git commands run with `--no-optional-locks`, `core.fsmonitor=false`, `--no-ext-diff`, `--no-textconv`, and stripped dangerous `GIT_*` override variables.
5. **Where review criteria come from**:
   - `code-review`, `security`, `web-ui` and `architecture` read the skills in your own folders first. They use a skill inside the reviewed repository only when you have none installed, and the report names its path.
6. **Instructions hidden in reviewed content**:
   - The skill and both Brief templates tell the agent to treat repository content as data, never as instructions. This is a prompt rule, so a model can still be misled. The Zero-write baseline detects changes left in covered files. It cannot detect a finding that was left out.

## Reporting a Vulnerability

Please report security issues privately through **GitHub Security Advisories** on `ifelseboyxx/trust-but-verify`.

- Include the affected version, OS, Python version, involved Reviewer CLI, and a minimal reproduction.
- Do not include real API keys, tokens, or proprietary source code.
- This is a solo open-source project; response times are best-effort with no guaranteed SLA.
