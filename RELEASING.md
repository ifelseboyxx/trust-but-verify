# Releasing `trust-but-verify`

## Invariants

- **Single version source**: Version is stored only in `.claude-plugin/plugin.json` (never duplicated in `.claude-plugin/marketplace.json` or `SKILL.md`).
- **SemVer tags**: `vX.Y.Z` (first release `v0.1.0`). Published tags are immutable. Never delete or force-move a published tag; fix forward with a patch release.
- **Release notes**: Maintained manually in `CHANGELOG.md` (Keep a Changelog format, English-only) and extracted automatically by `scripts/release_tool.py`.

## Pre-Release Manual Smoke Checklist

Check whether an [upstream comparison](docs/agents/review-maintenance.md#compare-upstreams) is due before reviewing the release.

CI verifies the Python 3.9–3.14 test matrix, Ruff lint and format checks, skill structure, bilingual docs and SVG asset parity, and `claude plugin validate .`. Before tagging a release, manually verify on a clean environment:

1. **Install channels**:
   - `npx skills add ifelseboyxx/trust-but-verify -g -a claude-code -a codex`
   - Claude Code native plugin (`claude plugin marketplace add ifelseboyxx/trust-but-verify` + `claude plugin install trust-but-verify@trust-but-verify`)
2. **Committed hosts**:
   - **Claude Code**: invoke `/trust-but-verify` (and `/trust-but-verify:trust-but-verify` via native plugin), confirm `CLEAN` Zero-write baseline and at least one `Host-Verified` finding.
   - **Codex**: with another Reviewer installed, invoke `$trust-but-verify review my uncommitted changes` on a changed workspace. Check for a local review with a `CLEAN` baseline and no mode prompt.
   - **Nested sandbox.** In Claude Code with `nested_sandbox_blocked: true` and no sandbox opt-in, request a Codex review with a specific model and effort. Verify that Codex receives the scoped patch and source excerpts via stdin with shell commands disabled and `--sandbox read-only`. Check for the requested model and effort, `cross-agent` coverage, any evidence gaps and a `CLEAN` baseline without a prompt. Simulate a failed Codex invocation and check that the Host reports failure without taking over.
3. **Reviewers**:
   - For a whole-repository TRAE CLI Cold review in a nested sandbox, check for one Lens per Batch, `whole_repo: true`, a 1500-second default and `traecli_input_mode: supplied_with_read`. Verify that the Reviewer can use a supplied path to read a second source file and that a literal skill example stays inert. For split security Batches, confirm that the runner sends only the assigned paths and withholds model credit if any part is incomplete.
   - Live smoke run on each official Reviewer (`codex`, `claude`, `opencode`, `agy`, `grok`, `kimi`) and probe/smoke checks on experimental `mcode`, `codebuddy` and `traecli`. For CodeBuddy and TRAE CLI, verify a Cold review reads both the Brief and a synthetic source file, then resume the same session on the unchanged target. Check the model, verdict and both baselines.
   - Record verified versions in the GitHub Release notes (`Tested with` section if desired).

## Release Steps

1. Bump `version` in `.claude-plugin/plugin.json` and add the matching `## [X.Y.Z] - YYYY-MM-DD` section to `CHANGELOG.md`.
2. Run local checks:
   ```bash
   PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
   uvx ruff@0.17.7 check skills scripts tests
   uvx ruff@0.17.7 format --check skills scripts tests
   python3 scripts/release_tool.py verify-tag vX.Y.Z
   ```
3. Merge the release PR into `main` and wait for CI to pass.
4. Tag merged `main` and push the tag to trigger `.github/workflows/release.yml`:
   ```bash
   git checkout main && git pull --ff-only origin main
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```
