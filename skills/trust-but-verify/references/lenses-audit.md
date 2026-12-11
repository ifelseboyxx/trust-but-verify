# Repository Audit Lenses (Git History, PR Velocity, and Rework Retro)

Used for whole-repository health checks or time-windowed audits. Run only read-only commands (`git log`, `git show`, `git blame`, `gh pr list`, `gh pr view`; zero write operations). When no time window is specified, default to "last 14 days or last 30 commits (whichever provides the stronger sample)" and state the exact window used.

---

## `archaeology` — Git History Evolution and Legacy Debt Triage

- **Focus**: Inspect repository Git history, major merges/PRs, and architectural evolution to separate intentional design constraints from safely removable legacy baggage.
- **Required checks**:
  1. Trace core module evolution (`git log --stat`, major feature/refactor commits, `docs/adr/`) and flag validated **intentional designs** with their keep rationale.
  2. Identify **obsolete legacy/compatibility code**: branches, config keys, dead code, or adapters retained for removed features or retired host versions.
  3. Identify **half-migrated dual tracks**: overlapping old and new implementations of the same capability left behind by incremental iterations.
- **Exit criterion**: Three-column inventory: `Intentional Design (keep rationale)`, `Safely Removable Baggage (path:line + origin commit + pre-deletion check)`, and `Half-Migrated Dual Tracks (convergence recommendation)`.

## `pr-velocity` — PR Cycle Time and Collaboration Bottlenecks

- **Focus**: Analyze all PRs in the past `N` days (prefer `gh pr list --state all --limit 100 --json number,title,createdAt,mergedAt,closedAt,additions,deletions,changedFiles,reviews,commits`; if `gh` access or remote PRs are unavailable, degrade transparently to local branch/merge commit windows and state the fallback) to pinpoint slowest samples and structural bottlenecks.
- **Required checks**:
  1. Compute and list the slowest Top 3–5 PRs (created-to-merged time, diff size, review rounds).
  2. Classify bottleneck root causes: oversized PRs lacking vertical slicing, repeated review churn (unclear standards or missing local checks), slow CI/verification, merge conflicts, or shifting requirements.
  3. Recommend measurable process or tooling improvements (slicing granularity, local pre-flight checks, CI parallelization).
- **Exit criterion**: Exact window, sample size, Top slowest PR evidence table (PR/commit + cycle time + size + root-cause class), and prioritized bottleneck fixes.

## `rework-retro` — Defects, Rework, Reverts, and Shared Root-Cause Hardening

- **Focus**: Inspect `fix` and `revert` commits, high-churn files (`git log --name-only` hotspots), repeated patches, and rollbacks over the past `N` days—go beyond counting incidents to extract shared root causes and turn them into permanent guardrails.
- **Required checks**:
  1. Cluster high-churn files and `fix`/`revert` streaks; group recurring (>= 2) failures into structural patterns (contract drift, missing test seam, unsynced sibling entry points, unchecked environment assumptions, error-prone manual steps).
  2. Assign each shared root cause to the **highest feasible prevention layer** (eliminate structurally rather than relying on memory):
     1. **Architectural elimination**: single source of truth, one supported entry point, hidden internals so invalid states cannot be expressed;
     2. **Types / Lint / CI**: tighten types or static checks with error messages naming the exact replacement;
     3. **Behavioral tests**: assert observable behavior and show how the test turns red on the historical bug;
     4. **Docs / Agent rules (last resort)**: reserve for judgment calls that cannot be checked mechanically; delete stale rules once higher layers cover them.
  3. Audit existing verification scripts (`pyproject.toml`, `package.json`, `scripts/`, CI) for checks that already exist but are unwired or incomplete before proposing new ones.
- **Exit criterion**: Each recurring rework cause mapped to commit evidence, one concrete prevention carrier, chosen enforcement layer, and reason if a higher layer was infeasible.
