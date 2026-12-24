# AGENTS.md

Guidelines for agents working in the `trust-but-verify` repository.

## Project invariants

- **Runtime & platform**: Pure Python 3.9+ standard library with zero runtime dependencies (no `package.json`, no Node toolchain, no third-party Python packages). Target macOS and Linux (Windows via WSL).
- **Distribution layout**: `skills/trust-but-verify/` holds distribution artifacts only (`SKILL.md`, `scripts/*.py`, `references/*.md`, `agents/openai.yaml`).
- **Tests location exception**: Keep all tests under repo-root `tests/`, outside `skills/trust-but-verify/`. This overrides colocated `__tests__/` conventions so tests stay out of user installations and reviewed workspaces.
- **Single version source**: Bump version only in `.claude-plugin/plugin.json`.
- **Language scope**: Keep instructions, scripts, briefs, governance docs, and `GLOSSARY.md` in English. Public landing and deep-dive docs (`README.md`, `docs/lenses.md`, `docs/architecture.md`) carry `.zh-CN.md` siblings that must match in heading hierarchy, verbatim shell commands, JSON config schemas, localized natural-language examples, and localized SVG assets (`assets/*.zh-CN.svg` in Chinese).
- **Verification gate**: After code, skill, manifest, or doc edits, run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v` (zero errors, zero warnings), `uvx ruff@0.17.7 check skills scripts tests` and `uvx ruff@0.17.7 format --check skills scripts tests`. CI requires all three and also runs `claude plugin validate .` on the manifests.
- **Git hygiene**: Leave changes in the working tree for review; run `git commit` or `git push` only on explicit user authorization.

## Reference pointers

- **Upstream alignment, new review cases, missed defects or false positives** -> read [docs/agents/review-maintenance.md](docs/agents/review-maintenance.md).
- **Planning maps, specs, and local tickets** (`.scratch/<feature-slug>/`, gitignored) -> read [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).
- **Ticket `Status:` triage vocabulary** -> read [docs/agents/triage-labels.md](docs/agents/triage-labels.md).
- **Domain terminology (`GLOSSARY.md`) and ADR conventions** -> read [docs/agents/domain.md](docs/agents/domain.md).
