# trust-but-verify

[![CI](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/ifelseboyxx/trust-but-verify/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

English | [简体中文](README.zh-CN.md)

**See the evidence behind each code review.** `trust-but-verify` is a read-only skill that shows what was inspected, which claims hold up locally and what evidence is missing. It compares SHA-256 workspace snapshots before and after review.

Reviews run locally by default, even when other CLIs are installed. For an independent review, name a CLI or ask the Host to choose an external Reviewer.

![trust-but-verify overview](assets/architecture.svg)

| Review scenario | What the review can catch | Lenses |
| :--- | :--- | :--- |
| Returning to a native app from Settings | The scanner reuses a cached camera grant after the user revokes it, then offers no way to recover. | `app-ui`, `ux-friction`, `ripple` |
| Multiple entry points for one action | The toolbar protects locked tasks, but pressing Delete removes them without offering Undo. | `ux-friction`, `ripple` |
| CLI output contract | `queue --json` prints progress to stdout. Even with the right exit code, the caller fails to parse the JSON and skips the retry. | `code-review`, `ripple` |
| Streaming task status | An export streams a preview and then reports failure. The caller publishes the preview because the process exited 0. | `code-review`, `ripple` |
| Access scope across turns | A follow-up search keeps the conversation ID but drops a required account filter on a shared index. | `security`, `code-review`, `ripple` |
| Agent instructions | A skill that only a person may start misspells the setting that blocks automatic use. The Host ignores the unknown field, so the model can still start it. | `agent-docs`, `ripple` |

## What It Solves

- **Choose the review focus.** Name any of the [19 Lenses](docs/lenses.md) or let the Host select them for code, design, agent instructions, product experience or repository history.
- **Independent reviews.** Choose from `codex`, `claude`, `opencode`, `agy`, `grok`, `kimi`, `codebuddy`, `traecli` and `mcode`. Shared findings are merged by root cause and retain their sources.
- **See what each Reviewer is doing.** The Host reports the current file or command, tool calls and last output of every external Reviewer. `claude-hud`, `codex-hud`, `agy-hud`, `trae-hud` and `kimi-hud` show the same progress in the status bar, and [`watch`](docs/architecture.md) shows it in any terminal.
- **Pre/post zero-write gate**: A pure Python 3.9+ standard-library runner compares SHA-256 snapshots of Git `HEAD`, `status`, staged/unstaged diffs, `show-ref`, and untracked files before and after every review. Any post-run drift halts immediately with exit code `3`.
- **Separate confirmed defects from open questions.** The Host checks every `P0`, `P1` and core logic, security or architecture claim. It records counter-evidence for refutations and marks unresolved checks `Inconclusive`. Only `Host-Verified` defects count toward totals and authorized fixes.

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
/trust-but-verify review my changes with codebuddy using its default model
/trust-but-verify review my changes with traecli using its local model
/trust-but-verify use agent-docs only to check skills/release-notes
/trust-but-verify use app-ui only to check camera permission and scanner restoration on return from Settings
/trust-but-verify use web-performance to check the claim that mobile checkout loads faster, separating lab and field data
```

If a nested sandbox blocks shell commands, the runner sends Codex and TRAE CLI the patch, numbered source excerpts and evidence the Host adds. TRAE CLI can also use native `Read` on named files. The report identifies any gaps in coverage. If Codex fails, the Host reports the failure and only takes over if you explicitly allow a local review.

To review without the TRAE desktop app, sign in to [TRAE CLI](https://docs.trae.cn/cli_get-started-with-trae-cli) and request `traecli`. Both `traecli` and `codebuddy` follow their own local model settings unless you select a model in your request or [Reviewer config](docs/architecture.md). To check a finding on an unchanged workspace, ask a follow-up in the same conversation.

### Example review and follow-up

In a sample file, the docstring says applicants aged 21 and older qualify. The implementation uses `age > 21`. Here is an excerpt from a review with TRAE CLI.

```markdown
## Provenance
- Reviewer: `traecli` · `code-review` · `cross-agent`
- SHA-256 baseline: CLEAN

### F01 [P2] Eligible applicants aged 21 are rejected
- Host-Verified · gate.py:1 defines an inclusive minimum. At gate.py:4, allowed(21) returns False.
- Verification: Check that ages 20, 21 and 22 return False, True and True.
```

**Does this also reject a 22-year-old?**

No. At `gate.py:4`, `22 > 21` is true. Only the lower boundary is wrong.

## Deep-Dive Docs

| Guide | What You'll Find |
| :--- | :--- |
| **[What It Verifies: 19 Named Lenses](docs/lenses.md)** | Full map of 19 Lenses in 4 categories, per-lens criteria, scenario auto-routing, and live local upstream skill discovery |
| **[Architecture, Safety & Configuration](docs/architecture.md)** | Two execution modes, 3-layer split, 6-step lifecycle, repo layout, 4 verification guardrails, supported hosts, 9 Reviewer CLIs, and optional `~/.config/trust-but-verify/config.json` |
| **[Security Policy](SECURITY.md)** | Exact trust boundaries, secret scrubbing, and what the SHA-256 baseline excludes |
| **[Contributing & Testing](CONTRIBUTING.md)** | Local Python 3.9–3.14 test commands, Ruff checks, and adapter contribution rules |
| **[Review quality comparison](tests/evaluation/README.md)** | Reproducible cases for comparing native, local and multi-CLI reviews |
| **[Glossary](GLOSSARY.md)** & **[Changelog](CHANGELOG.md)** | Canonical domain terms and release history |

## License

[MIT](LICENSE)
