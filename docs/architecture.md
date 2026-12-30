# Architecture, Safety Guardrails & Configuration

[Back to README](../README.md) | English | [简体中文](architecture.zh-CN.md)

Prompt-only review skills ask an LLM to remember safety flags, parse raw CLI logs, track timeouts, and verify clean git trees by hand. `trust-but-verify` splits semantic judgment from deterministic Python guardrails across three layers and adapts cleanly from single-agent use to parallel multi-CLI verification.

## Two Execution Modes: Single-Agent to Multi-Agent

| Execution mode | When it runs | How it executes | What it covers |
| :--- | :--- | :--- | :--- |
| **Local Mode** (`local-subagent` or `local-inline`) | Default, even with other CLIs installed | Runs directly as a read-only review skill inside your Host agent (prefers a fresh read-only native subagent for Cold-review separation, otherwise inline read-only), gated by `audit_runner.py prepare` and `verify` | All 19 Lenses, live upstream skill composition, pre/post SHA-256 Zero-write baseline, local `path:line` evidence, and honest `local-*` Provenance |
| **Multi-Agent Verify** (`cross-agent`) | You name a Reviewer or request external review | Dispatches external Reviewer CLIs in parallel read-only Cold review via `audit_runner.py run`, then runs full Host-grounding locally | Everything above plus cross-model anti-same-source independence, multi-CLI `Consensus` / `Unique (<cli>)` convergence, `Refuted claims` archival, and same-session `Follow-up` |

If a nested sandbox blocks shell commands for Codex or TRAE CLI, the review stays in `cross-agent` mode. By default, the runner keeps `--sandbox read-only` and sends the Brief, any patch and relevant source excerpts through stdin. Both Reviewers keep the requested model and reasoning effort.

Codex can only assess supplied evidence in this mode. TRAE CLI can also use native `Read` for named files. For a whole-repository Cold review the runner includes a filtered Git file list of up to 12 KiB. A `security` Batch with explicit `targets` receives its assigned paths instead. The Host checks findings against local source and reports coverage gaps. If Codex fails, other requested Reviewers continue. The Host reports the failure and substitutes a local review only with your explicit permission.

## Three-Layer Split

1. **Layer 1: Skill Control Plane (`SKILL.md` + 9 `references/*.md`, run by the Host agent)**
   The Host agent owns semantic judgment. It infers review scope, picks Local vs Multi-Agent mode, routes across 19 Lenses, reads locally installed upstream skills live, and writes scoped Briefs. After execution, it verifies claims against local source and writes the final report in your **Output language**.
2. **Layer 2: Deterministic Python Runner (`scripts/*.py`, pure Python 3.9+ stdlib)**
   Each runner module stays within 500 lines. `probe` checks CLI capabilities and resolves names to candidate models. `prepare` captures a SHA-256 baseline and optionally generates a patch. `run` dispatches isolated Batches in parallel, parses bounded output and verifies the baseline. `status` reports live startup confirmation and progress snapshots. `watch` draws them in a terminal. `cancel` stops a selected Batch. `verify` checks the baseline after local reviews. `cleanup` removes owner-marked temporary directories.
3. **Layer 3: Review Execution Plane (Local Mode or 9 External Reviewer CLIs)**
   When a nested sandbox blocks shell commands for Codex or TRAE CLI, the runner generates up to 96 KiB of evidence including the file list, if present. It numbers excerpts from patch hunks and `targets` and uses symbol matches to find possible definitions, callers and tests. The Host checks matches and adds relevant Git or PR evidence.

## Six-Step Lifecycle

1. **Lock inputs.** Start with explicit targets. Otherwise check recently discussed or edited targets, uncommitted changes and the branch diff in order. Use the first non-empty scope. Ask for scope only if all four are empty. Set the **Output language** and choose the **Execution mode** without a prompt.
2. **Route Lenses & compose skills**: Auto-route by scenario or honor named Lenses, load only the matching `references/lenses-*.md` file(s), resolve installed local upstream skills live, and batch within each Reviewer's `Lens budget` (1–4 standard; 1–2 for a **Slow reviewer**).
3. **Prepare isolated workspace**: Run `audit_runner.py prepare` to create `$TMPDIR/trust-but-verify-*` with an ownership marker, optional `diff.patch` and pre-run `baseline.json`. Then gather any required Git or PR evidence and write Briefs and (in Multi-Agent Mode) `jobs.json`. If no Batch has enough evidence, run `verify` before stopping.
4. **Execute & gate zero writes**: Emit a concise dispatch line, then run `audit_runner.py run` (Multi-Agent Mode) or execute locally and close with `audit_runner.py verify` (Local Mode). Any mutation or baseline error halts on exit code `3` (`DIRTY`).
5. **Ground & converge**: Check `P0`/`P1` and core claims against local source, merge multi-Reviewer duplicates into `Consensus` / `Unique (<cli>)`, and archive disproved claims under `Refuted claims`.
6. **Report & handoff**: Output the grounded report in **Output language** (preserving fixed English machine tokens and honest `Execution mode` Provenance) and leave `<repo_root>` read-only unless your triggering message explicitly authorized fixes after reporting.

## Four Safety & Trust Guardrails

Asking an AI agent to review a live repository introduces four failure modes: mutating files during review, repeating the author's blind spots, hallucinating bugs that contradict the code, or silently dropping Lenses and swapping models. `trust-but-verify` handles each risk in sequence and prints the resulting proof in every report.

![How trust-but-verify keeps reviews safe and trustworthy](../assets/verification-layers.svg)

### 01. Workspace Integrity (`Zero-write baseline`)

Before and after every review (`prepare` + `run` in Multi-Agent Mode, or `prepare` + `verify` in Local Mode), `audit_runner.py` hashes Git `HEAD`, `git status --porcelain -uall`, staged and unstaged diffs, `git show-ref` (all branches and tags), direct disk bytes and mode bits of every tracked and untracked file, and non-ignored empty directories (or a directory walk covering files, modes, symlinks, and empty directories outside Git). In Multi-Agent Mode, each official Reviewer defaults to per-CLI read-only flags, stages temp briefs strictly under `$TMPDIR/trust-but-verify-*`, and runs with unrelated cloud/deploy, dangerous `GIT_*`, and peer-vendor tokens stripped from its environment.

Any post-run hash change or baseline capture failure halts immediately with exit code `3` (`DIRTY`) and stops before reporting.

**Explicit boundary**: The SHA-256 baseline excludes `.gitignore`d untracked files and directories in Git repos, non-Git cache exclusions (`.git`, `node_modules`, `.venv`, `venv`, `.pytest_cache`, and `.DS_Store`), `.git/` internals outside refs (hooks, local config), external symlink targets, files outside `<repo_root>`, and outbound network calls made by a Reviewer CLI. Experimental `mcode` checks writes post-run only and cannot block writes upfront. See [SECURITY.md](../SECURITY.md).

In Local Mode, the review runs project code only in a temporary copy outside the repository. An in-place run can leave ignored caches that the baseline does not cover.

### 02. Perspective Isolation (`Cold review` & Consensus)

- **In Local Mode**: When your Host supports isolated read-only subagents (`local-subagent`), reviews run in a fresh context separated from the editing chat; when running `local-inline`, Provenance states single-model inline scope honestly.
- **In Multi-Agent Verify**, the Host uses the CLIs you name. If you request external review without naming a CLI, it first checks `host_preferred_reviewer` for an installed CLI other than itself. If none is configured or available, it follows the priorities in the host table below. Each Cold review starts a fresh **Cold review** session (round 2+ injects only concise `Prior Decisions / Wontfix`). With two or more Reviewers, duplicate root causes merge into **`Consensus`** while single-CLI findings stay **`Unique (<cli>)`**, with optional same-session **`Follow-up`** on an unchanged repo.

For a Follow-up, the Host passes the previous clean `baseline.digest` as `previous_digest`. It must match the new `prepare` result’s `digest`. The runner checks the workspace again before dispatch. A missing or different digest calls for a fresh Cold review. With matching digests but no session ID, use a targeted Brief. For a question about a local finding, the Host compares the same digests and answers from source.

### 03. Claim Accuracy (`Host-grounding`)

Before emitting the final report, the **Host agent** checks local `path:line`, symbols, and read-only command output for every `P0`, `P1`, and core logic, security, or architecture claim:

- Verified findings receive **`Host-Verified`**.
- Checked claims with insufficient evidence are **`Inconclusive`**. Record what is missing and how to resolve it. Unchecked non-core `P2` claims remain **`External-Unverified`**. Both stay outside confirmed defect totals and fixes.
- Disproved claims move into a dedicated **`Refuted claims`** table with exact one-line counter-evidence, keeping the Reviewer's original quote verbatim when it replied in another language.

### 04. Execution Provenance

Every report opens with `Execution mode` (`cross-agent`, `local-subagent`, or `local-inline`) plus parsed CLI version, `session_id`, `model`, `effort`, duration, steps/tool counts, and token usage. Reviewer output (`parsed`) takes precedence over selected settings, then local CLI configuration (`local config`) and `CLI default`. The Host carries a nonempty model ID from `probe` into `jobs.json` with its `model_source` (`user config`, `opencode.model`, `opencode.small_model` or `discovery`). A model supplied alone is `explicit`. A model carried into a Follow-up is labeled `previous run`. Timeouts (`timeout_partial`), retries, salvage rounds, dropped Lenses (`missing_lenses`), and offline fallbacks (`Lens Fallback`) appear right beneath Provenance.

In a Cold review, read delivery and coverage separately. After a normal exit, `status: success` means every assigned section arrived in the required format. A missing or malformed section gives `incomplete`. Use the final `results` for model and effort, even when the startup snapshot differs.

Each `lens_coverage` entry is `complete`, `partial` (a delivered section with a stated evidence gap), `missing` or `malformed`. Only absent sections appear in `missing_lenses`. Only `complete` sections qualify for top-level `coverage[lens].complete`. The Host checks the Lens criteria before counting Reviewers and distinct models. A source trace may settle a code path without a live test. A required measurement still needs data. The Host can verify individual findings from partial work. Follow-ups use direct verdicts.

Codex and TRAE CLI can interpret a quoted skill name as an invocation before the model sees the request. The runner escapes dollar prefixes in standard input and explains how to read them. It prefixes a leading slash command with a text instruction. The original Brief and source files stay unchanged.

Claude, CodeBuddy, agy, Kimi and OpenCode receive a fresh attachment directory per Cold invocation, containing only the assigned Brief and optional patch. A session resume adds no new attachment grant.

If a line or the entire JSONL stream exceeds the capture limit, Claude, CodeBuddy, Kimi and OpenCode fail that round even on exit 0. A truncated OpenCode round cannot start salvage or contribute recovered sections.

OpenCode allows 24 steps. The runner can resume the same session once with tools disabled for up to 420 additional seconds, preserving first-round findings. This covers a timeout without output, an empty normal exit or reasoning cutoff after completed steps, and a normally completed Cold review with missing or malformed sections.

Ordinary permission denials stop the run. A denial qualifies for that same tool-free wrap-up only when both conditions hold.

- The Cold review completed at least one step and a successful `read` or `grep` in the same session. Required sections are still missing or malformed.
- Two consecutive completed `invalid` tool events report that `bash` is unavailable. The very next event ends the session with its only error, `UnknownError: The user rejected permission to use this specific tool call.`, and the process exits with code 1.

The wrap-up uses existing evidence and never retries `bash`.

When the model declares a lower variant, salvage steps `--variant` down on `xhigh` or `max` runs and strictly below the round-1 tier after a reasoning-exhausted cutoff (selecting a declared `low`, `none`, or `medium` variant if round-1 omitted `--variant`) to cut wrap-up reasoning overhead. Models without a matching lower variant keep the round-1 setting. A timeout with usable text retains `timeout_partial`. Grok reports empty or truncated timeout output separately from invalid JSON.

For background reviews, the Host checks CLI launches with `status --work-dir <dir> --wait 10` and reports each model, effort and Lens assignment. It waits for changes with `status --work-dir <dir> --since <revision> --wait 60`. Actionable failures such as quota exhaustion take priority while other Batches continue. Each active Batch also shows what its CLI is doing, its tool calls and the seconds since its last output. Grok prints only when it finishes, so it has no steps to show. Progress snapshots omit report bodies. Use final results after baseline verification.

You can follow the same progress yourself:

- **Status bar**: `claude-hud`, `codex-hud`, `agy-hud`, `trae-hud`, `kimi-hud` or any other reader of the shared progress file shows the running reviews that its own session started.
- **Any terminal**: open the project directory and run `python3 <skill_dir>/scripts/audit_runner.py watch`. It lists every review in the project and names the Host that started each one.

### Shared progress file (Agent Progress v1)

Each `run` writes one JSON file to `$AGENT_PROGRESS_DIR`, or `${XDG_STATE_HOME:-~/.local/state}/agent-progress/` when unset. Readers and writers share only this format, so neither needs the other installed.

```json
{
  "version": 1,
  "source": "trust-but-verify",
  "pid": 4242,
  "caller": "codex",
  "session_id": "01a2c62a-4d6c-7470-a827-f7cd27ed97ee",
  "cwd": "/abs/project",
  "started_at": 1798603615.8,
  "closed_at": null,
  "jobs": [
    {
      "id": "gemini-core",
      "agent": "agy",
      "name": "Gemini",
      "title": "Core review",
      "state": "running",
      "started_at": 1798603615.8,
      "last_at": 1798603640.1,
      "ended_at": null,
      "action": { "kind": "read", "target": "auth.py" },
      "steps": 17,
      "reason": ""
    }
  ]
}
```

- `caller` is the Host CLI and `session_id` is its session. A status bar uses them to hide reviews started elsewhere. Both are empty when unknown, which every status bar then shows. This is the case for MiniMax Code, which sets no variable that names it, and for a Host started from another Host's shell, where the variables of both are present. `session_id` is set only for Claude Code, Codex and Antigravity CLI.
- `state` is `queued`, `running`, `success`, `failed`, `timeout`, `timeout_partial` or `cancelled`. An `incomplete` report appears as `failed` with the missing Lenses in `reason`. A rerun adds its number to `title`.
- `action.kind` is `read`, `search`, `edit`, `run`, `tool`, `think` or `reply`. Targets and reasons are redacted, shortened and stripped of terminal control characters.
- Files are private to your user, replaced atomically and removed by a later run after 24 hours. The runner writes none when the folder lies inside the reviewed repository. A write failure turns the file off and leaves the review running.

Use `cancel --work-dir <dir> --only <id>` to stop one Batch. Append `--only <id>` or `--only <id1>,<id2>` to the original `run` command to rerun selected Batches in parallel. Keep the retained workspace, full Batch list and output path. Only `timeout_sec` may change. The runner rechecks the baseline, preserves the other Batches and records earlier attempts. With `--out`, each completion atomically updates the file. Wait for `baseline.clean` to be true before using it.

## Repository Layout & Progressive Disclosure

The installed distribution lives entirely inside `skills/trust-but-verify/` and carries zero tests, zero Node files, and zero third-party packages. `SKILL.md` stays compact by disclosing adapter contracts, templates, and Lens criteria behind branch-specific pointers under `references/`:

```text
trust-but-verify/
├── .claude-plugin/               # Claude Code plugin & marketplace manifests (single version source)
├── docs/                         # Progressive deep-dive guides (lenses & architecture, EN + ZH)
├── skills/trust-but-verify/      # Installed skill distribution (strict whitelist enforced by tests)
│   ├── SKILL.md                  # 6-step Host agent control plane
│   ├── agents/openai.yaml        # Codex UI metadata & manual-invocation policy
│   ├── references/               # Loaded on demand per branch/lens
│   │   ├── cli-adapters.md       # Reviewer capabilities, depth mapping, config, jobs.json schema
│   │   ├── report-format.md      # Cold review Brief, Follow-up Brief, Final Report schema
│   │   ├── lenses-upstream.md    # Core Engineering (4 lenses: live local skills + offline baselines)
│   │   ├── lenses-agent-docs.md  # Core Engineering (agent-docs)
│   │   ├── lenses-critique.md    # Critical Thinking (7 lenses)
│   │   ├── lenses-audit.md       # Engineering Governance & Retro (3 lenses)
│   │   ├── lenses-product.md     # Product Experience (ux-friction, motion)
│   │   ├── lenses-app-ui.md      # Product Experience (app-ui)
│   │   └── lenses-web-performance.md # Product Experience (web-performance)
│   └── scripts/                  # Pure Python 3.9+ stdlib runner (each module <= 500 lines)
│       ├── audit_runner.py       # CLI entrypoint: probe / prepare / run / status / watch / cancel / verify / cleanup
│       ├── safe_io.py            # dir_fd-anchored atomic file I/O and repo-boundary path guards
│       ├── session_store.py      # Repo-outside workdirs, strict baseline binding & race-free cleanup
│       ├── baseline_gate.py      # SHA-256 Git/non-Git workspace snapshots (tracked, untracked, empty dirs)
│       ├── workspace.py          # Filtered diff.patch (incl. 0-commit HEAD) and hardened git commands
│       ├── registry.py           # CLI profiles, depth/effort clamping, read-only local probe
│       ├── user_config.py        # Atomic ~/.config/trust-but-verify/config.json loader
│       ├── process_exec.py       # Bounded subprocess capture/streaming, killpg, token scrubbing
│       ├── stream_filters.py     # Per-CLI JSONL stream line strippers for bounded log capture
│       ├── parsers.py            # Per-CLI stdout/stderr/JSONL stream & Provenance parsers
│       ├── report_sections.py    # Lens section structure and evidence gaps
│       ├── adapters.py           # Job parser, unified DISPATCH + Claude and CodeBuddy adapters
│       ├── progress.py           # Background startup confirmation and progress snapshots
│       ├── activity.py           # Current tool and target from each CLI's live output
│       ├── agent_progress.py     # Shared progress file for status bars
│       ├── progress_view.py      # `watch` terminal view
│       ├── redaction.py          # Secret redaction and terminal-safe text
│       ├── dispatch.py           # Parallel dispatch, cancellation, reruns and coverage
│       ├── evidence.py           # Bounded numbered source excerpts
│       ├── exec_adapter.py       # Codex and TRAE CLI sandboxes and final messages
│       ├── grok_adapter.py       # Grok read-only tools and stop reasons
│       ├── models.py             # OpenCode discovery and candidate matching
│       ├── opencode_adapter.py   # opencode --pure + models --verbose passthrough + 420s salvage
│       └── cli_adapters_extra.py # agy / kimi / mcode adapters
├── scripts/release_tool.py       # Tag/version check and CHANGELOG release-note extractor
└── tests/                        # Repo-root unittest suite (excluded from installed skill dir)
```

### Key Design Choices

- **Zero hardcoded models**: Models rotate faster than skills get updated. Leaving `model` unset lets each CLI use the model you already configured locally, while `Review depth` (`light` / `standard` / `deep`) adjusts reasoning effort only.
- **No `tests/` inside `skills/trust-but-verify/`**: Users install `skills/trust-but-verify/` directly into their environments. Keeping tests in the repo root prevents test fixtures from bloating skill installs or polluting reviewed workspaces.
- **Generic `opencode --pure` plugin support**: Passing `--pure` disables local plugins and MCPs for safety, which would otherwise hide plugin-injected provider models. The adapter queries `opencode models <provider> --verbose` ahead of time and forwards the resolved model metadata and supported `variants` via `OPENCODE_CONFIG_CONTENT`.

## Supported Hosts

| Host agent | Support tier | Install & invocation | Notes |
| :--- | :--- | :--- | :--- |
| **Claude Code** | Committed & tested | `npx skills add` (`/trust-but-verify`) or native plugin (`/trust-but-verify:trust-but-verify`) | Defaults to Local Mode. For external review, prefers `codex` when installed |
| **Codex** | Committed & tested | `npx skills add` (`$trust-but-verify`) | Defaults to Local Mode. For external review, prefers `claude`, then `agy` |
| `agy`, `opencode`, Gemini CLI, Cursor/Grok Build, other SKILL.md + shell agents | Documented, best-effort (untested) | `npx skills add -a <agent>` | Works in Local Mode or Multi-Agent Mode; Gemini CLI ignores `disable-model-invocation` and may auto-trigger |
| `claude.ai` web/desktop upload, Skills API | Not supported | — | No local shell or repository workspace for `audit_runner.py` SHA-256 verification |

## External Reviewer CLIs (Optional Multi-Agent Upgrade)

| Reviewer (alias) | Tier | Read-only mechanism | Lens budget |
| :--- | :--- | :--- | :---: |
| `codex` | Official | Native `--sandbox read-only`. If a nested sandbox blocks shell commands, Codex reviews the evidence supplied via stdin by default. | 1–4 |
| `claude` | Official | `--tools "Read,Grep,Glob"` + `--permission-mode plan` + `--strict-mcp-config` | 1–4 |
| `opencode` | Official | `--pure --agent plan`, denies write/bash/MCP, isolates attachments, passes plugin-registered model metadata via `opencode models --verbose` | 1–4 |
| `agy` | Official | `--mode plan --disable-slash-commands`, denies write/web/subagents/`mcp(*)`, read-only command regex | 1–4 |
| `grok` | Official | `--permission-mode plan --disable-web-search --no-subagents --no-memory --tools read_file,grep,list_dir --deny MCPTool` | 1–4 |
| `kimi` | Official (**Slow reviewer**) | Cold-review `--agent-file` disabling write/shell/web/subagent tools (`-S` Follow-up inherits the session profile because Kimi CLI forbids combining `--agent-file` and `-S`) | 1–2 |
| `codebuddy` | Experimental | Restricts tools to `Read,Grep,Glob` with `dontAsk`, strict MCP isolation and user settings only. Select by name or configured preference. | 1–4 |
| [`traecli`](https://docs.trae.cn/cli_non-interactive-execution) | Experimental | Runs `exec` and `exec resume` with `--sandbox read-only` and `--ask-for-approval never`. Select by name or configured preference. Uses the CLI login without the desktop app. | 1–4. For a whole-repository Cold review, the Host assigns one Lens per Batch. |
| `mcode` (`minimax`) | Experimental | Prompt guard + post-run SHA-256 Zero-write baseline only (cannot block writes upfront) | 1–4 |

## Optional Local Config

A named `probe` reports each Reviewer as `resolved`, `ambiguous` or `not_found` in JSON. Exit 0 means discovery completed. Inspect the per-name status and `model_source` before dispatch. Configured aliases take precedence. For an OpenCode model family, the runner prefers matching Reviewer settings, then `model` and finally `small_model`. A request for OpenCode itself keeps its usual default.

`lens_budget` sets a ceiling per Batch (1–8). The runner applies the lower of this setting and the model cap (four normally, two for slow models). `probe` reports the effective budget and a single-Lens `recommended_timeout_sec`. For a whole-repository TRAE CLI Cold review, the Host uses `reviewers[name].whole_repo` and sets `"whole_repo": true` in each Batch. The runner enforces one Lens per Batch for that scope.

For large independent security checks, the Host assigns one TRAE CLI Batch per trust boundary. Each Batch traces a complete flow. The Host counts that Reviewer once when every part has evidence. With DeepSeek Flash, a whole-repository Cold review uses `high` when the local TRAE CLI default is `xhigh`. Explicit effort, light or deep Review depth and Reviewer settings take precedence. The runner reports this adjustment as `effort_source: whole_repo`. A model output limit (`output_issue: output_limit`) calls for a narrower Cold review.

The default is 900 seconds per Batch, 1500 for a whole-repository TRAE CLI Cold review, Grok, OpenCode or at least three Lenses, and 1800 for slow reviewers. A Batch or Reviewer `timeout_sec` (1–7200 seconds) takes precedence. Results include `timeout_sec` and `timeout_source`.

If a nested sandbox blocks shell commands, you can explicitly allow Codex to run shell commands without its own write protection. Set `reviewers.codex.allow_nested_sandbox_fallback` to `true` in your config or `allow_nested_sandbox_fallback` to `true` for one Batch. If the outer sandbox permits writes, the SHA-256 check can detect changes only after the run.

Everything works with zero configuration. To customize personal Multi-Agent review defaults (such as keeping interactive Codex on `medium` while running reviews on `high`, defining short model aliases, or capping slow router models to 2 Lenses), create `~/.config/trust-but-verify/config.json`, or the same path under `$XDG_CONFIG_HOME` when it is set. Keep API keys out of this file:

```json
{
  "reviewers": {
    "codex": { "effort": "high" }
  },
  "aliases": {
    "fast-oc": "opencode:provider/model-id"
  },
  "slow_model_patterns": ["*/slow-tier/*"],
  "host_preferred_reviewer": {
    "codex": "agy"
  },
  "default_output_language": "en"
}
```

## Development & Verification

CI runs the Python 3.9–3.14 test matrix on Linux and macOS, Ruff lint and format checks, skill structure and bilingual docs/SVG parity tests, and `claude plugin validate .`. Those checks test the Python runner and mock adapters rather than live third-party CLIs on your machine.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```
