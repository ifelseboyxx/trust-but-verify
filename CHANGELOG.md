# Changelog

All notable changes to `trust-but-verify` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
