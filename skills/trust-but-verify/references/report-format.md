# Brief Templates and Final Report Schema

This reference defines three templates:
1. **External Brief Template** (written to `$TMPDIR/trust-but-verify-<ts>/brief-<batch>.md`)
2. **Targeted Follow-Up Brief** (used for a Follow-up when no `session_id` is available)
3. **Final Report Schema** (emitted by the Host agent after Host-grounding, in Standard or Compact Mode)

**Output language rules**:
- Brief templates are written in English and carry an explicit `Output language: <Output language>` line so Reviewers reply directly in the user's language.
- Copy user-supplied `Intent`, `Prior Decisions / Wontfix`, and follow-up text verbatim into the Brief.
- In the Final Report, translate headings, field labels, dispatch lines, and prose into **Output language** (for example, `Refuted claims` becomes `已证伪的外部指控` in Chinese). Keep fixed machine tokens verbatim in English: `P0`–`P3`, `Host-Verified`, `External-Unverified`, `Consensus`, `Unique (<cli>)`, `cross-agent`, `local-subagent`, `local-inline`, `No findings`, `CLEAN` / `DIRTY`, `F01` / `J01`, lens IDs, `### Lens: <id>`, and runner statuses (`success`, `timeout_partial`, `timeout`, `failed`).
- When a Reviewer replies in a different language than Output language, translate accepted findings into Output language and keep the Reviewer's original claim quote verbatim inside `Refuted claims`.

---

## 1. External Brief Template (Cold Review)

```markdown
# Read-Only External Review Brief

## Hard Contract
- Mode: Strictly read-only; zero writes to the repository. Read the pre-generated `<tmpdir>/diff.patch` first (contains `--stat` and filtered patch); inspect repository source files selectively only for surrounding context, symbol definitions, or `>500`-line truncations. Converge early and emit the full report.
- Output language: <Output language> (reply directly in this language; keep code symbols, file paths, and fixed tokens such as `P0`-`P3`, `### Lens: <id>`, and `No findings` verbatim in English).
- Evidence anchoring: Every finding must cite exact `path:line` or `commit <sha>` backed by repository code or read-only git facts.
- Lens completeness: Output an independent `### Lens: <lens_id>` section for every assigned Lens. If a Lens finds no issues, write `No findings` plus the exact files/commits inspected.
- Severity split: Separate hard defects (`P0`/`P1`/`P2`) from trade-offs or smell suggestions (`P3`).

## Repository and Scope
- Workspace root: `<repo_root>`
- Pre-generated diff: `<tmpdir>/diff.patch` (or `None; read target paths directly` when outside git diff)
- Review target: `<exact diff spec / file list / spec path / git time window>`
- Intent: `<one-sentence summary of what this change aims to achieve; state assumptions if uncertain>`
- Repository docs to consult first: `<AGENTS.md, GLOSSARY.md, docs/adr/*, spec paths, etc.>`

## Prior Decisions / Wontfix (omit on round 1)
<!-- Round 2+ Cold review only: prevent re-litigating settled trade-offs; omit old diffs and old full reports. -->
- Accepted trade-offs / Wontfix: `<settled decisions; do not re-raise unless a new hard defect emerges>`
- Fixed items to spot-check (optional): `<summary of findings fixed since the previous round>`

## Assigned Lenses
<Paste only the criteria for this Batch's Lenses from references/lenses-*.md, including resolved local upstream skills or offline fallback baselines>

## Required Output Structure
Emit one section per Lens:
### Lens: `<lens_id>`
- Inspected scope: `<exact files / commits / read-only commands checked>`
- Findings (sorted `P0` -> `P3`, or `No findings`):
  - `[P0|P1|P2|P3]` `<concise title in Output language>`
    - Location: `<path:line or commit sha>`
    - Problem: `<observable defect or violated contract/standard>`
    - Evidence: `<evidence tier (L2 file:line / L3 path trace / L4 read-only command) + concrete failure mode or counterexample>`
    - Target state: `<desired code, interface, or behavioral fix>`
    - Verification: `<concrete test, assertion, or command that proves the fix>`
```

---

## 2. Targeted Follow-Up Brief (No Session Available)

Use when the previous round returned no usable `session_id` and the user asks a Follow-up question while the repository is unchanged:

```markdown
# Read-Only Review Follow-Up

## Hard Contract
- Strictly read-only: verify against current repository source or read-only command output and answer directly with `path:line` evidence.
- Output language: <Output language>.

## Context
- Workspace root: `<repo_root>`
- Previous finding in question: `<F-ID, location, problem statement, and evidence summary>`

## User Follow-Up
<Verbatim user follow-up question>

## Required Output
- Direct verdict (confirm, revise, or retract the claim with exact `path:line` evidence)
- Updated target state and verification (only if the finding still holds)
```

---

## 3. Final Report Schema (Host-Grounded Output)

**Runtime anomalies** go directly beneath the Provenance summary. In both Standard and Compact modes, write one line for every `failed`, `timeout`, `timeout_partial`, retry, or salvage round (including successful recoveries), stating the Reviewer, affected Lenses, phase, log-confirmed cause from runner events/logs, and outcome (including uncovered Lenses). State only causes confirmed by logs or runner output.

Provenance metrics (`Session ID`, steps/tool calls, duration/usage) reflect the accepted run (noting `(round1+salvage)` when applicable). Ground partial findings from `timeout_partial` normally and mark uncovered Lenses explicitly.

Lead with conclusions; omit empty optional sections (`Multi-Reviewer Cross-Check` for single Reviewer, `Trade-Offs and Suggestions (P3)` when none, `Refuted claims` when zero).

- **Standard Mode** (default for multi-Lens or multi-Reviewer runs): full layout below.
- **Compact Mode** (single Reviewer + single Lens, quick check, or Follow-up): compress Provenance into a 2-line header, omit the Summary table, and go straight to verified findings (or follow-up verdict), `Refuted claims` (if any), and next steps.

```markdown
# External CLI Review Report  <!-- Translate headings/labels to Output language; keep fixed tokens in English -->

## Provenance
| Reviewer | Version | Session ID | Model / Effort | Focus (Lenses) | Duration / Steps·Tools / Usage |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `<cli or host>` | `<ver or ->` | `<session_id or ->` | `<model> (<source>) · <effort> (<source>)[ · <note>]` | `<focus> (<lens ids>[; uncovered: <ids>])` | `<dur / steps·tools / tokens>` |

- **Execution mode**: `<cross-agent | local-subagent (single-model) | local-inline (single-model)>`
- **Scope**: `<exact fixed point, diff spec, file list, or window>`
- **Intent**: `<one-sentence goal>`
- **Zero-write baseline**: `CLEAN (git status, refs, and workspace SHA-256 digest unchanged)`
- **Host-grounding coverage**: `<severities/items verified locally by Host agent>`
- **Lens Fallback**: `<lens_id> (built-in baseline used; local upstream skill not installed)` *(omit when all local skills hit)*

## Summary
| Lens | P0 | P1 | P2 | P3 | Status / Top Finding |
| :--- | --: | --: | --: | --: | :--- |
| `<lens_id>` | 0 | 1 | 2 | 0 | `<one-line top issue or No findings>` |

<!-- Retain only when >= 2 Reviewers participated -->
### Multi-Reviewer Cross-Check
- **Consensus**: `<finding IDs raised independently by >= 2 Reviewers>`
- **Unique (`<cli-a>`)**: `<finding IDs>`
- **Unique (`<cli-b>`)**: `<finding IDs>`

## Verified Findings

<!-- Sort P0 -> P1 -> P2. All P0/P1 must be Host-Verified; P2 must be honestly labeled Host-Verified or External-Unverified. -->

### F01 `[P1]` `<concise action-oriented title>`
- **Lens / Source**: `<lens_id>` · `<cli(s)>` (`Consensus` or `Unique (<cli>)`) · **`<Host-Verified | External-Unverified>`**
- **Location**: [`<basename>:<line>`](file:///<abs_path>#L<start>-L<end>)
- **Problem**: `<observable defect or violated contract/standard>`
- **Evidence**: `<concrete counterexample, ripple chain, abuse case, or state failure>`
- **Target state**: `<positive description of desired code, behavior, or interface>`
- **Verification**: `<machine-verifiable test or command proving the fix>`

## Trade-Offs and Suggestions (P3)
<!-- Omit when no P3 items exist -->
- **J01** (`<lens_id>` · `<cli>` · [`<basename>:<line>`](file:///<abs_path>#L<line>)): `<concise trade-off and suggested simplification>`

## Refuted claims
<!-- Omit when zero claims were disproved -->
| Reviewer | Lens | Claim | Local Counter-Evidence |
| :--- | :--- | :--- | :--- |
| `<cli>` | `<lens_id>` | `<Reviewer's claim, verbatim if non-Output language>` | `<exact file:line or command fact disproving it>` |

## Next Steps
<!-- Branch A: Review-only -->
The workspace remains strictly read-only. Reply with what you want to do next (for example: fix all verified `P0`/`P1` findings, fix `F01` only, follow up with `codex` on `F02`, or run a fresh Cold review after edits).

<!-- Branch B: Post-review fix explicitly authorized in the same request -->
<!-- Retitle to `## Proceeding to Fixes`, list the Host-Verified finding IDs being addressed, then edit. -->
```
