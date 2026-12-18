# Contributing

Pull requests, bug reports, and new Reviewer adapters are welcome.

## Development Environment

- **Runtime**: Pure Python 3.9+ standard library on macOS or Linux (Windows via WSL). No runtime dependencies and no Node.js toolchain.
- **Test location**: All tests live in the repo-root `tests/` directory, never inside `skills/trust-but-verify/`. That directory is the installed distribution artifact and is kept free of tests and dev files (enforced by `tests/test_skill_structure.py`).

## Verification

Run the full test and skill structure suite with one command:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

Run lint and formatting checks with Ruff:

```bash
uvx ruff@0.17.7 check skills scripts tests
uvx ruff@0.17.7 format --check skills scripts tests
```

## Review cases and upstream changes

Share a review scenario with the input and the decision you expected. A link or a small example is enough to start. Follow [review maintenance](docs/agents/review-maintenance.md) to compare upstream changes, reproduce misses or false positives and choose where a fix belongs.

## Guidelines

- Keep `skills/trust-but-verify/` strictly free of third-party dependencies, hardcoded model versions, and private environment couplings.
- Use canonical domain terminology from [GLOSSARY.md](GLOSSARY.md).
- Keep bilingual docs (`README.md`, `docs/lenses.md`, `docs/architecture.md` and their `.zh-CN.md` siblings) aligned in heading hierarchy, verbatim fenced code blocks, and localized diagram assets (`assets/*.zh-CN.svg` in Chinese), all checked by CI.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- Proposals for new Reviewer adapters must include concrete read-only enforcement mechanics, mock tests, and real-world smoke verification evidence.
