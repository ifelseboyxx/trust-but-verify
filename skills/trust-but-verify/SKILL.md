---
name: trust-but-verify
description: Read-only code review with 16 lenses, local evidence checks, a SHA-256 workspace baseline and optional multi-CLI review.
disable-model-invocation: true
---

# Trust But Verify (`trust-but-verify`)

Review `<repo_root>` read-only. Use [scripts/audit_runner.py](scripts/audit_runner.py) for the SHA-256 **Zero-write baseline** and external dispatch. The **Host agent** owns scope, evidence checks and the final report.

Follow Steps 1–6 in order. Satisfy each `Done when` gate before advancing, or stop at an explicit exit. Edit only after reporting and only with explicit permission in the triggering request.

## 1. Lock Scope, Output Language, Execution Mode, and Depth

Read [references/cli-adapters.md](references/cli-adapters.md) when choosing or confirming external **Reviewers** (anti-same-source priority), mapping **Review depth** to effort, checking a Reviewer's **Lens budget** or adapter constraints, or writing `jobs.json`.

Run read-only `probe` in parallel when checking installed external Reviewers, resolving configured aliases, or loading local/user config defaults:

```bash
python3 <skill_dir>/scripts/audit_runner.py probe [--cli codex,claude,opencode] [--offline]
```

Lock five inputs:

1. **Scope** (first non-empty match wins; if all four are empty, ask for scope in a single confirmation):
   1. Explicit files, directories, specs, commit range, or time window named by the user;
   2. Targets just discussed or modified in the current conversation;
   3. Uncommitted working tree changes (`git status --porcelain` non-empty -> `HEAD` plus untracked files);
   4. Current branch changes against the default branch (`BRANCH` -> `<default-branch>...HEAD`).
2. **Output language** (resolved per turn):
   1. Explicit language named by the user earlier in this conversation (holds until the conversation ends);
   2. Primary natural language of the triggering user message (ignoring code, paths, commands, and CLI names);
   3. Prior user message's natural language when the triggering message has none;
   4. `default_output_language` from optional `~/.config/trust-but-verify/config.json`, or English when unset.
3. **Execution mode**:
   - Honor an explicit local request or named Reviewer(s), including aliases. For a Follow-up or post-fix review, keep the prior Reviewer, model, effort and nested-sandbox decision unless the user switches.
   - Otherwise, when `probe` finds a non-self Reviewer, present scope and proposed Lenses, recommend a non-self Reviewer and offer `local` in one confirmation. Resolve ambiguous model families here.
   - With no non-self Reviewer, use Local mode directly. Prefer a fresh read-only native subagent (`local-subagent`), otherwise use `local-inline`. Use `cross-agent` for external Reviewers.
4. **Run mode**:
   - A question about a just-reported external finding is a candidate **Follow-up**. Carry the finding's Reviewer and Lens into Step 3 to check the workspace digest.
   - For a **Cold review**, start a fresh session. After fixes, include settled decisions and items to spot-check under `Prior Decisions / Wontfix`.
5. **Model and Review depth** (Multi-agent mode):
   - Omit `model` so each Reviewer uses its local CLI default unless specified by the user or optional user config.
   - Infer **Review depth** (`light`, `standard`, `deep`) semantically from the user's request; Review depth adjusts reasoning effort only, leaving the model unchanged.

Done when: exact scope, Output language, Execution mode (`cross-agent`, `local-subagent`, or `local-inline`), Reviewer list (if `cross-agent`), run mode (pending the Follow-up digest check), and any explicit model or Review depth overrides are locked with zero unresolved ambiguity.

## 2. Route Lenses and Split Batches

Honor user-named Lens IDs or map natural-language concerns; otherwise auto-route by scenario:

| Review scenario | Default Lenses | Conditional additions |
| :--- | :--- | :--- |
| Code or branch diff | `code-review`, `ripple` | Add `security` when touching input parsing, auth, file/path operations, external integrations, or sensitive data |
| Design, spec, or refactor | `reframe`, `adversarial`, `ripple` | Add `architecture` for core module boundaries; add `alternatives` when option trade-offs matter |
| Frontend UI or interaction | `web-ui`, `ux-friction` | Add `motion` when touching transitions, modals, state changes, or feedback |
| Repo health or retrospective | `cognitive`, `archaeology`, `rework-retro` | Add `pr-velocity` when given a time window and GitHub PRs exist |

Load only the Lens reference file(s) owning this turn's selected Lenses:

- **Core engineering (4)** — `code-review`, `security`, `web-ui`, `architecture` -> [references/lenses-upstream.md](references/lenses-upstream.md) (reads standard local upstream skills live; falls back to built-in baselines when absent)
- **Critical thinking (7)** — `first-principles`, `alternatives`, `reframe`, `ripple`, `cross-domain`, `adversarial`, `cognitive` -> [references/lenses-critique.md](references/lenses-critique.md)
- **Engineering governance & retro (3)** — `archaeology`, `pr-velocity`, `rework-retro` -> [references/lenses-audit.md](references/lenses-audit.md)
- **Product experience (2)** — `ux-friction`, `motion` -> [references/lenses-product.md](references/lenses-product.md)

Group orthogonal Lenses into parallel Batches. For external Reviewers, use the effective `lens_budget` from `probe` and check model overrides against [cli-adapters.md](references/cli-adapters.md). Assign up to four Lenses per local subagent. Defer history and PR sampling until Step 3.

Done when: each selected Lens has a planned Batch and each Core engineering Lens has a local skill or offline baseline.

## 3. Prepare Read-Only Workspace and Briefs

Capture the baseline. Supply `--diff` only for change reviews. Use `--paths` to narrow a diff. For files, specs or history, list the targets directly in the Brief.

```bash
python3 <skill_dir>/scripts/audit_runner.py prepare \
  --repo "<repo_root>" \
  [--diff HEAD|BRANCH|<range>] \
  [--paths p1,p2] \
  [--keep-build]
```

For a candidate Follow-up, compare `prepare.digest` to the previous clean `run` result's `baseline.digest`. If either is missing or they differ, start a fresh Cold review of the relevant scope, without reusing the session. Otherwise follow the [Follow-up Batch contract](references/cli-adapters.md).

Only after `prepare` succeeds, collect [history and PR evidence](references/lenses-audit.md) for the relevant Lenses. Record coverage gaps and omit Lenses without the required evidence. If no Batch remains, run the `verify` command in Step 4, Branch B for baseline verification and cleanup. Report any baseline failure and all gaps, state that no review ran, and stop.

Use [report-format.md](references/report-format.md) for the appropriate Brief. Include only assigned criteria and supporting facts. Use `diff.path` only if present. Write `brief-<batch-id>.md` inside `work_dir` for each new session. For `local-inline`, use the checklist directly. For `cross-agent`, write [jobs.json](references/cli-adapters.md) in the same directory.

Done when: `prepare` succeeded, every Batch has its inputs, and every Follow-up has a matching digest. On exit `3`, halt and report the baseline failure.

## 4. Announce Dispatch and Execute

Emit one plain-text dispatch notice in **Output language** (unwrapped text, outside fenced blocks), then execute by branch:
- Single Batch (`cross-agent` or `local`): `<Dispatching review|Dispatching follow-up>: <cli|local-subagent|local-inline> (<model · effort|single-agent>) — <focus> (<lens ids>)` (add one `Scope: <exact scope>` line when skipping confirmation or re-reviewing).
- Multiple Reviewers or Batches: one header line with scope, followed by one bullet per Batch.

### Branch A: Multi-agent mode (`cross-agent`)

For `codex` with `nested_sandbox_blocked: true`, apply the [nested sandbox procedure](references/cli-adapters.md) first.

```bash
python3 <skill_dir>/scripts/audit_runner.py run \
  --repo "<repo_root>" \
  --work-dir "<work_dir>" \
  --jobs "<work_dir>/jobs.json"
```

Handle runner outcomes strictly by branch:
- `baseline.clean == false` (exit code `3`): halt immediately, report the dirty baseline diff to the user, and stop before Host-grounding.
- Exit `1`: correct invalid inputs before dispatch. On a missing or mismatched `previous_digest`, use a fresh Cold review. Clean up any abandoned work directory.
- `status == "failed"` (`workdir_retained_reason == "failed_job"`): retry a fixable non-timeout failure at most once in place for the failed Batches only. If the runner retained a clean work directory, run:
  ```bash
  python3 <skill_dir>/scripts/audit_runner.py cleanup --work-dir "<work_dir>"
  ```
- `timeout_partial` or `timeout`: ground any partial output as-is and report uncovered Lenses (`missing_lenses`) explicitly instead of launching a second Cold review.

For every status, including `success`, report `missing_lenses` as uncovered. Preserve the clean `baseline.digest` with the Reviewer settings and session ID in this conversation.

### Branch B: Local mode (`local-subagent` or `local-inline`)

Execute the Brief(s) strictly read-only—reading `<work_dir>/diff.patch` first when present and inspecting `<repo_root>` read-only (dispatching fresh read-only native subagent(s) in `local-subagent`, or executing Lens-by-Lens directly in `local-inline`). Then verify the **Zero-write baseline** and clean up `work_dir`:

```bash
python3 <skill_dir>/scripts/audit_runner.py verify \
  --repo "<repo_root>" \
  --work-dir "<work_dir>"
```

If `baseline.clean == false` (exit code `3`), halt immediately and report the dirty baseline diff to the user before reporting.

Done when: dispatch notice emitted, all Batches (or local Lens checks) settled, `baseline.clean == true` verified (otherwise halted), and `work_dir` removed.

## 5. Grounding and Convergence

Check every `P0`, `P1` and architectural, security or logic claim against local `path:line`, execution paths or read-only facts. Reassess severity using the [Brief rubric](references/report-format.md). For Follow-ups, check the direct verdict and evidence against the original finding. For each Cold review, check the Lens exit criteria even when the runner found complete sections.

- Confirmed: mark `Host-Verified` with local evidence. Ground every `local-inline` finding directly.
- Disproved: move to `Refuted claims` with one line of counter-evidence.
- Checked but unresolved: mark `Inconclusive` with the missing fact and a decisive check. Keep unchecked non-core `P2` claims separate as `External-Unverified`.
- With multiple Reviewers, merge duplicate root causes and label independent reports `Consensus` or `Unique (<cli>)`.

Done when: all mandatory checks have evidence or a documented gap, every claim has a disposition, and only confirmed defects count toward totals or authorized fixes.

## 6. Emit Report and Handoff

Follow the mode selection and Final Report Schema in [references/report-format.md](references/report-format.md). Translate user-facing prose into **Output language**. Identify single-model reviews, all anomalies, fallback sources and gaps. Use `No findings` only for completed checks.

Finish by handoff branch:
- **Review-only request**: keep `<repo_root>` read-only and offer concise next steps (fix verified `P0`/`P1`, follow up on a specific `F01`, run a post-edit Cold review, or cross-check with another Reviewer CLI when in Local mode).
- **Post-review fix explicitly authorized in the triggering message**: emit the complete report first, then proceed directly to fixing the authorized `Host-Verified` findings.

Done when: complete report emitted in Output language with honest Execution mode and Provenance, every requested Lens accounted for, and `<repo_root>` stayed untouched during review.
