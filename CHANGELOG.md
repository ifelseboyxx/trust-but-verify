# Changelog

All notable changes to `trust-but-verify` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.9.1] - 2026-12-30

### Changed

- The progress file also names the session when TRAE CLI or Kimi Code is the Host, so `trae-hud` and `kimi-hud` can show only their own session's reviews.

## [0.9.0] - 2026-12-30

### Added

- `status` shows what each running Reviewer is doing, its tool calls and the seconds since its last output. The Host includes them in its updates.
- `run` writes a shared progress file (Agent Progress v1) that `claude-hud`, `codex-hud`, `agy-hud` and other status bars can show. It names the Host session, so a status bar can show only its own reviews. The file stays outside the reviewed repository and contains no report text.
- `watch` shows the progress of this project's reviews in any terminal and names the Host that started each one.

### Changed

- `agy` and `mcode` run with `stream-json`, so their steps are visible during the review. The final result and its parsing are the same. CLI versions without this format are no longer supported.

## [0.8.0] - 2026-12-25

### Added

- `agent-docs`, a Lens for skills, `AGENTS.md` and other agent instructions. It checks when each document loads, how each step ends, where required rules sit and whether repeated rules agree.
- A default route for agent instructions. It selects `agent-docs` and `ripple`, also when a `SKILL.md` is part of a code change. It adds `security` when the instructions grant tools, run commands on load or act on untrusted input.
- Offline evaluation cases for agent instructions and for instructions hidden in reviewed content, in `tests/evaluation/cases/`.

### Changed

- Upstream Lenses look in the user's own skill folders before the reviewed repository. A repository can no longer replace criteria that the user installed. If only the repository has a matching skill, the report names its path.
- Local reviews and both Brief templates treat repository content as data, never as instructions. Before, only Grok and shell-restricted Codex and TRAE CLI runs received this rule.
- Local reviews run project code, tests and builds in a temporary copy outside the repository. Running them in place could leave caches or build output there.

### Fixed

- Lens criteria no longer ask for counts or a verdict on the last line of a section. A clean section that did so failed the format check and lost its coverage.
- A question about a finding from a local review no longer starts a new review while the workspace is unchanged.
- Local mode reads `default_output_language` from `$XDG_CONFIG_HOME` when it is set.
- When a Reviewer name matches several models, the Host records the gap, lists the candidates and continues with the resolved Reviewers. The adapter reference also allowed it to stop and ask, which contradicted Step 1.
- The Codex `short_description` is within the 25 to 64 characters that Codex asks for.
- The verification gate in `AGENTS.md` includes `ruff format --check`, which CI already required.

## [0.7.0] - 2026-12-19

### Added

- Whole-repository Cold review policy for `traecli` (and aliases resolving to it): set `"whole_repo": true` on each Batch to enforce one Lens per Batch and a 1500-second default timeout (with `probe` reporting `reviewers[name].whole_repo`). Split large independent `security` reviews by trust boundary; model credit is withheld unless every assigned boundary completes.
- Nested-sandbox support for `traecli` via `probe_exec_sandbox`: keeps `--sandbox read-only`, disables shell tools, supplies bounded working-tree evidence (`traecli_input_mode: supplied_with_read`) including up to 12 KiB of filtered Git file paths on whole-repository Cold reviews (assigned `targets` for split `security` Batches), and permits native `Read` on named files.
- Detect TRAE CLI model output-limit failures as `output_issue: output_limit` and lower inherited local `xhigh` effort to `high` (`effort_source: whole_repo`) for DeepSeek Flash whole-repository Cold reviews unless overridden by explicit effort, depth, or Reviewer config.
- Offline delivery and coverage evaluation case in `tests/evaluation/cases/delivery.md`.

### Changed

- Separate Cold review delivery from coverage: extract section classification into `scripts/report_sections.py`, treat `complete` and `partial` sections as delivered (`status: success` on normal exit), keep `partial` out of `coverage[lens].complete`, retain the temporary workspace when a clean run has `partial` gaps, and report `Report delivery` and `Lens coverage` separately in Provenance.
- Add a `Review evidence` field to the Cold review template (moving `ripple` cleared paths and propagation checks there, with confirmed risks reported once under `Findings`).
- Require gap details after `Uncovered` lines in Cold review sections, marking bare `Uncovered` markers as `malformed`.
- Escape `$`-prefixed skill mentions and prefix leading slash commands as literal review text on Codex and TRAE CLI stdin.

## [0.6.0] - 2026-12-18

### Added

- Experimental `traecli` Reviewer for read-only reviews and session Follow-ups through TRAE CLI without the desktop app. Select it by name or configured preference. Rename any existing `traecli` alias before upgrading to keep the optional config valid. The name `trae` remains available for aliases.

## [0.5.0] - 2026-12-18

### Added

- Experimental CodeBuddy Reviewer with local model and effort discovery, read-only tool selection and session Follow-ups. Rename any existing `codebuddy` alias before upgrading. A collision with this built-in name invalidates the optional user config.
- The on-demand `web-performance` Lens checks page speed and Core Web Vitals claims against source, lab traces and field data.
- The on-demand `app-ui` Lens checks native controls, navigation, OS permissions, lifecycle and system integrations. WebView page reviews use `web-ui`. Reviews spanning the host and page share interaction checks.
- A maintainer guide tracks upstream revisions and review cases with failing, clean and insufficient-evidence inputs.

### Changed

- Check shared actions across native app entry points, CLI output through its consumer, interrupted transitions and keyboard access after layout shifts. Load motion criteria for transitions or animated feedback. Check final task status after partial output and effective access scope per worker or turn.

### Fixed

- Exclude truncated Claude, CodeBuddy, Kimi and OpenCode event streams from coverage, including OpenCode salvage.
- Scope attachment grants to the assigned Brief and optional patch per invocation across Claude, CodeBuddy, agy, Kimi and OpenCode.
- Remove the stale CLI count from `probe --help`.
- OpenCode reviews now name the allowed inspection tools. If repeated unavailable Bash calls trigger a terminal denial after successful reads, a Cold review can finish missing sections once with all tools disabled. Other permission denials stop the run.

## [0.4.1] - 2026-12-16

### Changed

- OpenCode salvage now triggers on reasoning-exhausted cutoffs after completed steps (ignoring numeric token counts in error text), steps `--variant` down to a declared lower tier on `xhigh` or `max` runs and reasoning-exhausted cutoffs, and records `salvage.effort` and step-down notes for Provenance reporting.
- `scripts/release_tool.py` now validates manifest JSON shapes with `TypeError`, ignores level-2 headings inside Markdown code fences, supports Keep a Changelog linked headings, and rejects duplicate version sections.
- Repository structure tests now verify the top `CHANGELOG.md` release heading through `release_tool.verify_tag`, check `.github/actions/` and local action targets for SHA pinning, and prune ignored directories during scans.

### Fixed

- Prevented OpenCode streams with fatal error events from being marked `success`, preserved full error payloads for recovery classification before truncating reported anomalies, and unwrapped nested JSON error messages.
- Guarded all JSONL and adapter parsers against `RecursionError` on deeply nested inputs, classified `agy` and `mcode` timeouts consistently as `timeout` or `timeout_partial`, handled explicit JSON `null` stop reasons in Grok, and appended Codex stderr anomalies.
- Prevented leaked child processes on stream setup errors in `process_exec.py`, added bounded grandchild pipe draining without false timeouts, redacted and gated `get_cli_version` on zero exit codes, and resolved `true` via `PATH` in `probe_codex_sandbox`.
- Ignored user `color.diff`, `color.ui`, `diff.noprefix`, and `diff.mnemonicPrefix` Git config during patch generation, rejected Git subdirectories in `generate_diff_patch` and `capture_baseline`, replaced recursive ignored-directory traversal with level-by-level BFS in `baseline_gate.py`, fixed EOF pure-deletion hunks in `evidence.py`, and fixed Python 3.9 and 3.10 TOML fallback parsing for inline comments, quoted values, and dotted keys.

## [0.4.0] - 2026-12-14

### Added

- Track Reviewer startup, progress and failures with `status`. Cancel individual Batches or rerun selected Batches while preserving completed reports and earlier attempts.
- Inspect coverage for each Lens. Reports distinguish complete, partial, missing and malformed sections and retain supported findings from partial reviews.
- When a nested sandbox blocks Codex shell access, the runner supplies numbered source excerpts from the patch and target files, including potential definitions, callers and tests.

### Changed

- The runner records where each model selection came from and preserves that information across retries and Follow-ups.
- Review timeouts account for the Reviewer and the number of assigned Lenses. OpenCode can resume an incomplete review once to finish missing or malformed sections.

### Fixed

- Resolve configured OpenCode models during discovery and distinguish Grok timeouts with empty or truncated output from invalid JSON.

## [0.3.1] - 2026-12-13

### Fixed

- When a nested sandbox blocks shell commands, Codex now reviews the supplied patch and source excerpts via stdin by default. The runner keeps the requested model, effort and read-only sandbox.
- The Host reports evidence gaps and Codex failures. It substitutes a local review only with explicit permission.

## [0.3.0] - 2026-12-13

### Changed

- Reviews default to Local mode without a selection prompt. Request an external review or name a Reviewer to use another CLI.
- When a nested sandbox blocks Codex, the Host reviews the affected Lenses locally and reports the gap in independent coverage. A Codex-only request fails without substitution. Existing explicit sandbox opt-ins still apply.

### Added

- Failed Codex Batches now report `nested_sandbox_blocked: true` when sandbox initialization blocks execution, even if the initial probe succeeded.

## [0.2.0] - 2026-12-12

### Breaking changes

- Every `jobs.json` Batch now requires a non-empty `lenses` array. Keep the Brief's English field labels when writing localized replies.
- Follow-ups require `previous_digest` from the earlier clean `baseline.digest`. Run `prepare` again after upgrading. The digest now includes the repository root. Start a fresh Cold review if the previous digest is missing or the workspace has changed.

### Changed

- The runner reports incomplete Cold review sections in `missing_lenses` even when the Reviewer exits successfully. It ignores fenced examples in Markdown lists and distinguishes timestamps and URL ports from Follow-up evidence.
- Reports separate `Inconclusive` claims from confirmed defects, unchecked claims and refutations. Only confirmed defects count toward totals and authorized fixes.
- The Host gathers shared history evidence after capturing the baseline, with external diff drivers and text conversion disabled. Reviewers inspect named targets directly when no patch is supplied.

### Added

- A review quality comparison fixture and scoring guide in `tests/evaluation/`.

## [0.1.0] - 2026-12-11

### Added

- Portable agent skill package under `skills/trust-but-verify/` with Claude Code plugin manifests (`.claude-plugin/{plugin,marketplace}.json`) and zero runtime dependencies (pure Python 3.9+ standard library).
- Deterministic review runner (`audit_runner.py` with `probe`, `prepare`, `run`, `verify`, and `cleanup`) supporting single-agent Local Mode out of the box and Multi-Agent Verify when external Reviewer CLIs are installed, enforcing filtered `diff.patch` generation, isolated temporary workspaces with ownership markers, and pre/post SHA-256 Zero-write baseline verification across Git `HEAD`, `status`, staged/unstaged diffs, `show-ref`, and untracked files.
- Seven external Reviewer adapters: `codex`, `claude`, `opencode` (with generic `opencode models <provider> --verbose` plugin-model passthrough under `--pure`, isolated attachments, and tool-free salvage), `agy`, `grok`, `kimi` (Slow reviewer), and `mcode` (experimental).
- Sixteen named review Lenses across four categories (Critique, Repository Audit, Product UX & Motion, and Upstream Engineering Standards with live standard-path skill composition and built-in offline baselines).
- Model-free defaults following each user's local CLI configuration, `Review depth` (`light` / `standard` / `deep`), transparent Provenance reporting, and an optional local override file (`~/.config/trust-but-verify/config.json`).
- Host-grounding workflow with `Host-Verified`, `External-Unverified`, `Consensus`, `Unique (<cli>)`, and `Refuted claims` archival, following the user's Output language.
- Progressive bilingual documentation (`README.md` + `docs/lenses.md` + `docs/architecture.md` with `.zh-CN.md` siblings) backed by 6 localized Fireworks Style 1 SVG diagrams (`assets/{architecture,lenses,verification-layers}{,.zh-CN}.svg`).
- CI matrix across Ubuntu (Python 3.9–3.14) and macOS, Ruff lint and format checks, skill structure and bilingual README/SVG parity validator, official `claude plugin validate`, and tag-triggered GitHub Release workflow.
