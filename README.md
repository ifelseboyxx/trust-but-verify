# trust-but-verify

[![CI](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

English | [简体中文](README.zh-CN.md)

**A read-only, 16-lens code review skill backed by a SHA-256 zero-write gate.** Use `trust-but-verify` out of the box with a single coding agent (such as Codex-only or Claude Code-only) across 16 structured review **Lenses**. When you have additional agent CLIs installed (`codex`, `claude`, `opencode`, `agy`, `grok`, `kimi`, `mcode`), it upgrades to parallel **Multi-Agent Verify**, dispatching external CLIs in **Cold review** and running **Host-grounding** against local source before reporting.

> Single-agent review out of the box; cross-model verification (**Claude Code builds + Codex reviews**, **Codex builds + Claude reviews**, or multi-CLI cross-checks) whenever extra CLIs are available.

![trust-but-verify overview](assets/architecture.svg)

## What It Solves

- **16 named Lenses across 4 dimensions**: Reviews cover Core Engineering (`code-review`, `security`, `web-ui`, `architecture`), Critical Thinking (`first-principles`, `alternatives`, `reframe`, `ripple`, `cross-domain`, `adversarial`, `cognitive`), Engineering Governance (`archaeology`, `pr-velocity`, `rework-retro`), and Product Experience (`ux-friction`, `motion`). The four Core Engineering Lenses also read installed local upstream skills live, falling back to built-in baselines when absent.
- **Zero lock-in from single-agent to multi-agent**: Works immediately inside one Host agent with zero extra CLIs and zero hardcoded models. Installing additional Reviewer CLIs unlocks anti-same-source cross-model reviews, `Consensus` / `Unique (<cli>)` convergence, and same-session `Follow-up` debates.
- **Pre/post zero-write gate**: A pure Python 3.9+ standard-library runner compares SHA-256 snapshots of Git `HEAD`, `status`, staged/unstaged diffs, `show-ref`, and untracked files before and after every review. Any post-run drift halts immediately with exit code `3`.
- **Host-grounding with `Refuted claims`**: Before emitting the report, your Host agent verifies every `P0`, `P1`, and core logic, security, or architecture claim against local `path:line`, moving disproved claims into a dedicated `Refuted claims` table with one-line counter-evidence.

## Quick Start

Requires **Python 3.9+** on **macOS or Linux** (WSL on Windows) and a local `SKILL.md` + shell agent such as **Claude Code** or **Codex**. Node.js 22.20+ is needed only for the `npx skills add` installer; the skill itself has zero third-party dependencies.

### Install

**Option 1: Universal Agent Skills CLI (Recommended)** — installs into Claude Code (`/trust-but-verify`) and Codex (`$trust-but-verify`) with no namespace prefix (`DISABLE_TELEMETRY=1` disables `npx skills` anonymous telemetry):

```bash
DISABLE_TELEMETRY=1 npx skills add ifelseboyxx/trust-but-verify -g -a claude-code -a codex
```

**Option 2: Claude Code Native Plugin** — installs via Claude Code's built-in marketplace (invokes as `/trust-but-verify:trust-but-verify`):

```bash
claude plugin marketplace add ifelseboyxx/trust-but-verify
claude plugin install trust-but-verify@trust-but-verify
```

### Run a Review

Invoke the skill manually in any language; report headings, prose, and external replies follow your **Output language**:

```text
/trust-but-verify review my uncommitted changes
/trust-but-verify first-principles and adversarial review on docs/rfc-auth.md
/trust-but-verify deep security and ripple review with codex and claude
```

Sample report excerpt (fixed English status tokens stay greppable in any language):

```markdown
## Provenance
| Reviewer | Version | Session ID | Model / Effort | Focus (Lenses) | Duration / Steps·Tools / Usage |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `codex` | `OpenAI Codex v0.176.0` | `0199-abc` | `example-codex (parsed) · high (parsed)` | Code, security & ripple (`code-review`, `security`, `ripple`) | `48.2s / - / -` |

- **Execution mode**: `cross-agent`
- **Zero-write baseline**: `CLEAN (git status, refs, and workspace SHA-256 digest unchanged)`

## Verified Findings

### F01 `[P1]` Reject symlink escape before reading diff attachment
- **Lens / Source**: `security` · `codex` (`Unique (codex)`) · **`Host-Verified`**

## Refuted claims
| Reviewer | Lens | Claim | Local Counter-Evidence |
| :--- | :--- | :--- | :--- |
| `codex` | `ripple` | `cleanup` deletes arbitrary directories under `/tmp` | `session_store.py` (`is_safe_temp_dir`) requires `trust-but-verify-*` prefix and `.trust-but-verify-owner.json` marker |
```

## Deep-Dive Docs

| Guide | What You'll Find |
| :--- | :--- |
| **[What It Verifies: 16 Named Lenses](docs/lenses.md)** | Full 4-category × 16-lens visual map, per-lens criteria, scenario auto-routing, and live local upstream skill discovery |
| **[Architecture, Safety & Configuration](docs/architecture.md)** | Two execution modes, 3-layer split, 6-step lifecycle, repo layout, 4 verification guardrails, supported hosts, 7 Reviewer CLIs, and optional `~/.config/trust-but-verify/config.json` |
| **[Security Policy](SECURITY.md)** | Exact trust boundaries, secret scrubbing, and what the SHA-256 baseline excludes |
| **[Contributing & Testing](CONTRIBUTING.md)** | Local Python 3.9–3.14 test commands, Ruff checks, and adapter contribution rules |
| **[Glossary](GLOSSARY.md)** & **[Changelog](CHANGELOG.md)** | Canonical domain terms and release history |

## License

[MIT](LICENSE)
