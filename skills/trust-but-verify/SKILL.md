---
name: trust-but-verify
description: Read-only 16-lens code review skill with SHA-256 zero-write verification; works single-agent out of the box and upgrades to multi-CLI verification.
disable-model-invocation: true
---

# Trust But Verify (`trust-but-verify`)

Run strictly read-only, 16-Lens reviews on `<repo_root>` backed by [scripts/audit_runner.py](scripts/audit_runner.py) and a pre/post SHA-256 **Zero-write baseline**. Operate directly inside the **Host agent** (**Local mode**) when no other Reviewer CLI is installed or when the user asks for a local review; upgrade to **Multi-agent mode** whenever external **Reviewers** are installed or named, dispatching parallel **Cold review** sessions and verifying every claim via **Host-grounding**.

Keep `<repo_root>` untouched throughout review; edit code after reporting only when the triggering user message explicitly authorized post-review fixes. Execute Steps 1–6 in order and satisfy each step's `Done when` gate before advancing.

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
3. **Execution mode** (zero dead ends for single-agent users):
   - **Multi-agent mode (`cross-agent`)**:
     - Dispatch directly when the user named specific Reviewer(s) or a configured alias (including built-in `minimax` -> `mcode`).
     - Ask once when no Reviewer is named and `probe` finds `>= 1` non-self Reviewer CLI (or when a router/family is ambiguous or the user asks to pick models/efforts): present locked scope and initial Lenses first, with the anti-same-source non-self Reviewer first and `local` (single-agent) as an explicit option.
   - **Local mode (`local-subagent` or `local-inline`)**:
     - Dispatch directly with zero confirmation when the user asks for a local/single-agent review OR when `probe` finds no non-self external Reviewer CLI (run directly inside the Host agent rather than spawning a nested copy of the Host's own CLI).
     - Prefer a fresh read-only native subagent (`local-subagent`) when the Host supports isolated subagents for **Cold review** separation; otherwise run inline read-only (`local-inline`).
4. **Run mode** (zero interruption inside the same conversation):
   - **Follow-up** (asking about a just-reported Multi-agent finding while `<repo_root>` is unchanged): reuse the prior round's Reviewer, model, effort, nested-sandbox policy, and `session_id` (falling back to `Targeted Follow-Up Brief` when no `session_id` exists) and dispatch directly.
   - **Post-fix Cold review** (same Reviewer already used in this conversation without a switch request): launch a fresh **Cold review** session with the same Reviewer, model, effort, and nested-sandbox policy, injecting accepted trade-offs and recently fixed items under `Prior Decisions / Wontfix`.
   - **Initial Cold review**: start fresh with zero prior conversation anchoring.
5. **Model and Review depth** (Multi-agent mode):
   - Omit `model` so each Reviewer uses its local CLI default unless specified by the user or optional user config.
   - Infer **Review depth** (`light`, `standard`, `deep`) semantically from the user's request; Review depth adjusts reasoning effort only, leaving the model unchanged.

Done when: exact scope, Output language, Execution mode (`cross-agent`, `local-subagent`, or `local-inline`), Reviewer list (if `cross-agent`), run mode, and any explicit model or Review depth overrides are locked with zero unresolved ambiguity.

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

Split Lenses into parallel Batches respecting each Reviewer's **Lens budget** (1–4 standard; 1–2 for a **Slow reviewer** such as `kimi` or models matched by `slow_model_patterns` / `lens_budget <= 2`; 1–4 per subagent Batch in `local-subagent`), grouping orthogonal Lenses together.

Done when: every selected Lens is assigned within budget, every required Lens file has been read, and every Core engineering Lens has resolved either a matched local upstream skill or its offline baseline.

## 3. Prepare Read-Only Workspace and Briefs

Create `$TMPDIR/trust-but-verify-*`, filtered `diff.patch`, and the pre-run SHA-256 **Zero-write baseline**:

```bash
python3 <skill_dir>/scripts/audit_runner.py prepare \
  --repo "<repo_root>" \
  [--diff HEAD|BRANCH|<range>] \
  [--paths p1,p2] \
  [--keep-build]
```

Write into the returned `work_dir`:
1. One `brief-<batch-id>.md` per Batch following `External Brief Template` in [references/report-format.md](references/report-format.md) (or `Targeted Follow-Up Brief` for session-less Follow-up), injecting only that Batch's Lens criteria plus `Prior Decisions / Wontfix` from round 2 onward (for `local-inline`, use the Brief structure directly as your read-only checklist without extra temp files);
2. In Multi-agent mode, `jobs.json` matching the schema in [references/cli-adapters.md](references/cli-adapters.md).

Done when: `prepare` returned `work_dir` and `baseline.json`, all required Briefs (and `jobs.json` in `cross-agent` mode) are ready inside `work_dir`, and `<repo_root>` has zero writes.

## 4. Announce Dispatch and Execute

Emit one plain-text dispatch notice in **Output language** (unwrapped text, outside fenced blocks), then execute by branch:
- Single Batch (`cross-agent` or `local`): `<Dispatching review|Dispatching follow-up>: <cli|local-subagent|local-inline> (<model · effort|single-agent>) — <focus> (<lens ids>)` (add one `Scope: <exact scope>` line when skipping confirmation or re-reviewing).
- Multiple Reviewers or Batches: one header line with scope, followed by one bullet per Batch.

### Branch A: Multi-agent mode (`cross-agent`)

When dispatching `codex` from a Host agent whose shell runs inside an outer sandbox (causing `probe` to report `nested_sandbox_blocked: true`), run `audit_runner.py run` outside the Host's outer sandbox first (via the Host's single-command sandbox exemption/escalation) so `codex` executes inside its native `--sandbox read-only`. Only when the outer sandbox cannot be bypassed—and `reviewers.codex.allow_nested_sandbox_fallback` is not enabled in user config—ask once per conversation whether to set `allow_nested_sandbox_fallback: true` (honestly noting that a writable outer sandbox relies on the Brief + post-run SHA-256 gate rather than upfront write blocking) or switch Reviewers, then reuse that decision for the rest of the conversation.

```bash
python3 <skill_dir>/scripts/audit_runner.py run \
  --repo "<repo_root>" \
  --work-dir "<work_dir>" \
  --jobs "<work_dir>/jobs.json"
```

Handle runner outcomes strictly by branch:
- `baseline.clean == false` (exit code `3`): halt immediately, report the dirty baseline diff to the user, and stop before Host-grounding.
- `status == "failed"` (`workdir_retained_reason == "failed_job"`): retry a fixable non-timeout failure at most once in place, then run:
  ```bash
  python3 <skill_dir>/scripts/audit_runner.py cleanup --work-dir "<work_dir>"
  ```
- `timeout_partial` or `timeout`: ground any partial output as-is and report uncovered Lenses (`missing_lenses`) explicitly instead of launching a second Cold review.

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

- **Multi-agent mode & `local-subagent`** (full **Host-grounding**):
  - Verify every `P0`, `P1`, and every architectural, security, or logic claim against local `path:line`, symbols, and execution paths; stamp verified items `Host-Verified`.
  - Stamp verified `P2` items `Host-Verified`; stamp unverified `P2` items `External-Unverified`.
  - Move every claim disproved by local source or read-only facts into `Refuted claims` with exact one-line counter-evidence (keeping the Reviewer's original quote verbatim when it replied in another language).
  - When `>= 2` Reviewers ran, merge duplicate root causes and tag each finding `Consensus` or `Unique (<cli>)`.
- **`local-inline`**:
  - Anchor every finding directly to verified local `path:line` or `commit <sha>` and stamp it `Host-Verified`; omit `Multi-Reviewer Cross-Check` and `Refuted claims`.

Done when: every `P0`, `P1`, and core architectural/security/logic claim is verified locally (`Host-Verified`) or archived in `Refuted claims` with counter-evidence, every `P2` carries an honest verification label, and any multi-Reviewer duplicates are merged and tagged.

## 6. Emit Report and Handoff

Format the report using `Final Report Schema` in [references/report-format.md](references/report-format.md) (`Compact Mode` for single-Lens, quick Local checks, or Follow-up), translating headings, labels, and prose into **Output language** while keeping all fixed English machine tokens verbatim. Populate Provenance honestly—recording `Execution mode` (`cross-agent`, `local-subagent`, or `local-inline`), noting single-model scope in Local mode, and surfacing every runtime anomaly, retry, salvage round, uncovered Lens, and `Lens Fallback`.

Finish by handoff branch:
- **Review-only request**: keep `<repo_root>` read-only and offer concise next steps (fix verified `P0`/`P1`, follow up on a specific `F01`, run a post-edit Cold review, or cross-check with another Reviewer CLI when in Local mode).
- **Post-review fix explicitly authorized in the triggering message**: emit the complete report first, then proceed directly to fixing the authorized `Host-Verified` findings.

Done when: complete report emitted in Output language with honest Execution mode and Provenance, every requested Lens accounted for, and `<repo_root>` stayed untouched during review.
