---
name: trust-but-verify
description: Read-only code review with 16 lenses, local evidence checks, a SHA-256 workspace baseline and optional multi-CLI review.
disable-model-invocation: true
---

# Trust But Verify (`trust-but-verify`)

Review `<repo_root>` read-only. Use [scripts/audit_runner.py](scripts/audit_runner.py) for the SHA-256 **Zero-write baseline** and external dispatch. The **Host agent** owns scope, evidence checks and the final report.

Follow Steps 1–6 in order. Satisfy each `Done when` gate before advancing, or stop at an explicit exit. Edit only after reporting and only with explicit permission in the triggering request.

## 1. Lock Scope, Output Language, Execution Mode, and Depth

Once the scope is clear, proceed without asking the user to choose a mode, Reviewer or sandbox policy. For external requests, run `probe` once as a standalone command. Read its full stdout JSON for `user_config` and [Reviewer resolution](references/cli-adapters.md#reviewer-resolution). Use only `resolved` entries for dispatch. Omit `--cli` for an unnamed external review. Skip CLI discovery for Local mode.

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
   - Default to Local mode even when other CLIs are installed. Prefer a fresh read-only native subagent (`local-subagent`), otherwise use `local-inline`.
   - Use `cross-agent` when the user names Reviewers or aliases, or requests external review. For unnamed external requests, use the [Reviewer priority](references/cli-adapters.md#2-execution-mode-routing-review-depth-and-provenance). For Follow-ups, retain the original Reviewer, model, effort and constraints unless the user switches. For each Cold review, including post-fix reviews, honor explicit user choices and resolve other names from the current probe. A previous Host selection is not a user preference.
   - A Codex `probe` with `nested_sandbox_blocked: true` means shell commands are blocked. Keep Codex, the requested model and effort in `cross-agent` mode, including for Codex-only requests. Follow the [nested sandbox procedure](references/cli-adapters.md#nested-sandbox-procedure) and dispatch through Branch A without escalation or a prompt.
4. **Run mode**:
   - A question about a just-reported external finding is a candidate **Follow-up**. Carry the finding's Reviewer and Lens into Step 3 to check the workspace digest.
   - For a **Cold review**, start a fresh session. After fixes, include settled decisions and items to spot-check under `Prior Decisions / Wontfix`.
5. **Model and Review depth** (Multi-agent mode):
   - Use the model the user specified, otherwise copy the resolved `cli` and nonempty `model` from `reviewers[requested_name]`. Omit empty model values to use configured defaults.
   - Infer **Review depth** (`light`, `standard`, `deep`) semantically from the user's request; Review depth adjusts reasoning effort only, leaving the model unchanged.

Done when: scope, Output language, Execution mode for each assignment, a resolved CLI and model selection or an explicit gap for every requested Reviewer, run mode (pending the Follow-up digest check), and explicit model or Review depth overrides are set.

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

Group orthogonal Lenses into parallel Batches. For external Reviewers, use each resolved Reviewer’s `lens_budget` from `probe` and recheck explicit model overrides against [cli-adapters.md](references/cli-adapters.md). Assign up to four Lenses per local subagent. Defer history and PR sampling until Step 3.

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

Use [report-format.md](references/report-format.md) for the appropriate Brief. Include only assigned criteria and supporting facts. Use `diff.path` only if present. Write `brief-<batch-id>.md` inside `work_dir` for each new session. For `local-inline`, use the checklist directly. Include only external Batches in [jobs.json](references/cli-adapters.md). Skip Branch A if none remain. Omit `timeout_sec` to let the runner size each Batch unless the user sets a limit or observed runtime requires a longer budget.

For Codex without shell access, set `diff_path` when available and list additional source files in `targets`. Follow the [nested sandbox procedure](references/cli-adapters.md#nested-sandbox-procedure) for file reviews, Follow-ups and evidence gaps.

Done when: `prepare` succeeded, every Batch has its inputs, and every Follow-up has a matching digest. On exit `3`, halt and report the baseline failure.

## 4. Announce Dispatch and Execute

Announce the scope and planned Reviewers once in Output language. Treat the plan as pending until startup is confirmed. For Local mode, name the mode and assigned Lenses, then use Branch B.

### Branch A: Multi-agent mode (`cross-agent`)

When the Host can run a background command, launch `run` once in the background and keep its task handle. Run `status` in the foreground immediately. Keep the workspace until recovery and any local Batches finish.

```bash
python3 <skill_dir>/scripts/audit_runner.py run --repo "<repo_root>" --work-dir "<work_dir>" --jobs "<work_dir>/jobs.json" --keep-workdir --out "<work_dir>/results.json"
```

```bash
python3 <skill_dir>/scripts/audit_runner.py status --work-dir "<work_dir>" --wait 10
```

- **Confirm startup in chat.** Give started/total and name any queued or failed Batches. For each Reviewer show the configured model, effort and Lens IDs. Group shared Lenses once. Keep unknowns as `CLI default`. Only `started: true` confirms a CLI launch. A background task ID confirms only submission.
- **Stay in this turn until the command exits.** Follow [live updates](references/cli-adapters.md#live-updates) using the latest revision. Send a short chat update on meaningful changes and about every two minutes during silence. Never finish the turn with a promise to wait for a notification.
- **Interrupt the wait for actionable failures.** Tell the user immediately which Reviewer failed, the confirmed cause and code, what they can do now, and which other Batches continue. For an exhausted quota, let the user restore it while the others run. Retry only the affected IDs after the user confirms recovery and the current run exits cleanly. Never spend a retry on an unchanged quota error.
- If the Host only supports blocking commands, keep stderr visible and report observed outcomes as soon as control returns. If startup is unconfirmed, check the task handle and diagnostics before reporting or relaunching.

Read the final [runner results](references/cli-adapters.md#results) before grounding. For cancellation or selective reruns, follow [recovery](references/cli-adapters.md#recovery). Group eligible retries in one `run --only id1,id2` with the original job list. Only `timeout_sec` may change.
- `baseline.clean == false` (exit code `3`): halt immediately, report the dirty baseline diff to the user, and stop before Host-grounding.
- Exit `1`: correct invalid inputs before dispatch. On a missing or mismatched `previous_digest`, use a fresh Cold review. Clean up any abandoned work directory.
- A `failed` Codex Batch: report the failure and uncovered Lenses. Keep other Reviewers' results. Only use Branch B for the affected scope if the user explicitly allowed local substitution. If no review ran, clean up the retained clean workspace, report failure and stop before fixes.
- Other `failed` Batches: once its cause is resolved, retry a correctable failure in place at most once, counting any runner retry. Keep completed results.
- `incomplete`, `timeout_partial` or `timeout`: ground usable text, show the affected Lens IDs grouped by `lens_coverage` state and report any salvage outcome. Count only completed sections.
- `cancelled`: respect the cancellation. Report it without crediting coverage or restarting the Batch.

Preserve the clean `baseline.digest` with the Reviewer settings and session ID. If local work remains, continue to Branch B before cleanup. Otherwise remove any retained clean work directory:

```bash
python3 <skill_dir>/scripts/audit_runner.py cleanup --work-dir "<work_dir>"
```

### Branch B: Local mode (`local-subagent` or `local-inline`)

Execute only the planned or explicitly authorized local Batches. Read `<work_dir>/diff.patch` first when present. Inspect `<repo_root>` read-only using fresh native subagents in `local-subagent` or working Lens by Lens in `local-inline`. Then verify the **Zero-write baseline** and clean up `work_dir`:

```bash
python3 <skill_dir>/scripts/audit_runner.py verify \
  --repo "<repo_root>" \
  --work-dir "<work_dir>"
```

If `baseline.clean == false` (exit code `3`), halt immediately and report the dirty baseline diff to the user before reporting.

Done when: startup and actionable failures reported, every Batch has a terminal status, recovery is settled, every assigned Lens has a coverage result, `baseline.clean == true` verified (otherwise halted), and `work_dir` removed.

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

Done when: complete report emitted in Output language with honest Execution mode and Provenance, every requested Lens shows completed Reviewers and gaps, independent coverage counts are reported for multiple Reviewers, and `<repo_root>` stayed untouched during review.
