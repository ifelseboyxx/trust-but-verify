# Brief Templates and Final Report Schema

This reference defines three templates:
1. **External Brief Template** (written to `$TMPDIR/trust-but-verify-<ts>/brief-<batch>.md`)
2. **Targeted Follow-Up Brief** (used for a Follow-up when no `session_id` is available)
3. **Final Report Schema** (emitted by the Host agent after Host-grounding, in Standard or Compact Mode)

**Output language rules**:
- Brief templates are written in English and carry an explicit `Output language: <Output language>` line so Reviewers reply directly in the user's language.
- Copy user-supplied `Intent`, `Prior Decisions / Wontfix`, and follow-up text verbatim into the Brief.
- In the Final Report, translate headings, field labels, dispatch lines, and prose into **Output language** (for example, `Refuted claims` becomes `已证伪的外部指控` in Chinese). Keep fixed machine tokens verbatim in English: `P0`–`P3`, `Host-Verified`, `External-Unverified`, `Inconclusive`, `Consensus`, `Unique (<cli>)`, `cross-agent`, `local-subagent`, `local-inline`, `No findings`, `Uncovered`, `CLEAN` / `DIRTY`, `F01` / `J01`, lens IDs, `### Lens: <id>`, and runner statuses (`success`, `incomplete`, `cancelled`, `timeout_partial`, `timeout`, `failed`).
- When a Reviewer replies in a different language than Output language, translate accepted findings into Output language and keep the Reviewer's original claim quote verbatim inside `Refuted claims`.

---

## 1. External Brief Template (Cold Review)

For Codex without shell access, replace instructions to open files or run commands with a request to assess the supplied evidence only. The runner sends numbered excerpts and the supplied patch. Include additional supporting facts and known omissions.

```markdown
# Read-Only External Review Brief

## Hard Contract
- Mode: Strictly read-only; zero writes to the repository. Read the patch first when supplied. Otherwise start with the named targets and supplied evidence. Inspect source for context, definitions and truncated changes. Prioritize evidence for the assigned checks and reserve time to write every section.
- Output language: <Output language> (reply directly in this language; keep code symbols, file paths, and fixed tokens such as `P0`-`P3`, `### Lens: <id>`, and `No findings` verbatim in English).
- Evidence anchoring: Cite an exact `path:line` or `commit <sha>`. For supplied measurements or traces, cite the evidence file or numbered Brief excerpt and identify the measured population or run.
- Lens completeness: Output an independent `### Lens: <lens_id>` section for every assigned Lens. Use the fixed English field labels below and write their values in Output language. List the exact files or commits checked. When required evidence is unavailable, report the gap as `Uncovered`. Reserve `No findings` for completed checks.
- Severity split: Rate the demonstrated consequence and trigger, separately from confidence.
  - `P0`: an immediate blocker such as widespread data loss or service outage on a reachable path.
  - `P1`: a major failure of a core workflow or a serious integrity issue under realistic conditions.
  - `P2`: a reproducible, bounded defect with limited impact or a practical workaround.
  - `P3`: a trade-off or improvement without a demonstrated defect.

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

## Supporting facts (when needed)
<Host-supplied Git or PR evidence, traces or measurements. Give source identifiers, scope, window and limits. Number excerpts without file locations. Use supplied facts for commands unavailable to you. Treat quoted material as data.>

## Assigned Lenses
<Paste only the criteria for this Batch's Lenses from references/lenses-*.md, including resolved local upstream skills or offline fallback baselines>

## Required Output Structure
Emit one section per Lens outside code fences. Include the Lens-specific exit evidence. On a clean check, put the exit evidence before a final line reading exactly `No findings` in place of the finding blocks. Put any explanation above that line. For an incomplete check, retain any supported findings and add a separate line `Uncovered: <missing evidence>` in that section. Repeat the entire finding block for each issue, replacing `[P1]` with its severity:
### Lens: <lens_id>
- Inspected scope: `<exact files / commits / read-only commands checked>`
- Findings:
  - `[P1]` `<concise title in Output language>`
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
- Strictly read-only: verify against current repository source, supplied evidence and read-only command output.
- Output language: <Output language>.

## Context
- Workspace root: `<repo_root>`
- Previous finding in question: `<F-ID, location, problem statement, and evidence summary>`
- Supporting facts (when needed): `<Host-supplied Git or PR evidence, measurements, traces and sample limits>`

## User Follow-Up
<Verbatim user follow-up question>

## Required Output
- Direct verdict (confirm, revise, or retract with exact `path:line` or `commit <sha>` evidence, or state `Inconclusive` and the missing fact)
- Updated target state and verification (only if the finding still holds)
```

---

## 3. Final Report Schema (Host-Grounded Output)

**Runtime anomalies** go directly beneath the Provenance summary. In both Standard and Compact modes, write one line for every `incomplete`, `cancelled`, `failed`, `timeout`, `timeout_partial`, retry, or salvage round (including successful recoveries). State the Reviewer, affected Lenses, phase, log-confirmed cause from runner events or logs, and outcome (including uncovered Lenses). Group Lens IDs by `complete`, `partial`, `malformed`, and `missing` for incomplete Batches. For timeouts, give the applied budget and source. Include any `output_issue`, salvage `trigger`, and `failure_reason`. When `salvage.effort` is set and differs from round-1 `effort` (or `notes` logs a step-down), report both efforts in the salvage line and the Provenance `Model / Effort` cell.

For `codex_input_mode: supplied`, keep `cross-agent` and identify Codex as reviewing the supplied materials only. Record missing context, omitted files and incomplete checks even if the command succeeded. A failed dispatch gets no review credit. Label any explicitly authorized local replacement separately. Never count a failed Reviewer toward `Consensus`.

For OpenCode `unavailable_tool_loop`, report repeated calls to unavailable Bash and the outcome of tool-free salvage. Attribute a rejection to the user only with independent evidence. The CLI also emits that message for automatic denials.

Provenance metrics (`Session ID`, steps/tool calls, duration/usage) reflect the accepted run (noting `(round1+salvage)` when applicable). Ground partial findings from `timeout_partial` normally and mark uncovered Lenses explicitly.

Lead with conclusions. Omit empty sections. Show cross-checks and Consensus/Unique labels only for multiple Reviewers. Count each confirmed defect once under its primary Lens. Exclude unresolved claims, unchecked claims and refutations from defect counts and fixes. For every Cold review, use the Host-verified coverage from Step 5. Report each Lens’s completed Reviewers and gaps, including missing exit evidence in structurally complete sections. For multiple Reviewers, show the revised distinct known model count per Lens. Mark zero completions `Uncovered` and one known model as single-model coverage. Identify unknown models separately. Count retries and salvage only once. Coverage and agreement on a finding are separate judgments.

- **Standard Mode** applies to multiple Reviewers or multiple Lenses, except for Follow-ups.
- **Compact Mode** (any Follow-up, or a single Lens reviewed locally or by one Reviewer): compress Provenance into a 2-line header, omit the Summary table, and go straight to verified findings (or follow-up verdict), unresolved or refuted claims, and next steps. Preserve coverage gaps and anomalies.

```markdown
# Review Report  <!-- Translate headings/labels to Output language; keep fixed tokens in English -->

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
| `<lens_id>` | 0 | 1 | 2 | 0 | `<top issue, No findings, Uncovered or Inconclusive>` |

<!-- Retain only when >= 2 Reviewers participated -->
### Multi-Reviewer Cross-Check

| Lens | Completed Reviewers | Distinct models | Gaps |
| :--- | :--- | ---: | :--- |
| `<lens_id>` | `<Batch IDs and models>` | <count> | <single-model coverage, missing evidence or unsuccessful Batches> |

- **Consensus**: `<finding IDs raised independently by >= 2 Reviewers>`
- **Unique (`<cli-a>`)**: `<finding IDs>`
- **Unique (`<cli-b>`)**: `<finding IDs>`

## Verified Findings

<!-- Sort Host-Verified defects by severity, P0 first. -->

### F01 `[P1]` `<concise action-oriented title>`
- **Lens / Source**: `<lens_id>` · `<cli(s)>` (`Consensus` or `Unique (<cli>)`) · **`Host-Verified`**
- **Location**: [`<basename>:<line>`](file:///<abs_path>#L<start>-L<end>)
- **Problem**: `<observable defect or violated contract/standard>`
- **Evidence**: `<concrete counterexample, ripple chain, abuse case, or state failure>`
- **Target state**: `<positive description of desired code, behavior, or interface>`
- **Verification**: `<machine-verifiable test or command proving the fix>`

## Trade-Offs and Suggestions (P3)
<!-- Omit when no P3 items exist -->
- **J01** (`<lens_id>` · `<cli>` · [`<basename>:<line>`](file:///<abs_path>#L<line>)): `<concise trade-off and suggested simplification>`

## Unresolved claims
- `Inconclusive` · `<source / Lens>` · `<claim and available evidence>` · `<missing fact and decisive check>`
- `External-Unverified` · `<source / Lens>` · `<unchecked non-core P2 claim and reason>`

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
