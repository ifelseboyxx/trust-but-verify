# Changelog

All notable changes to `trust-but-verify` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
