# Reviewer Adapters and `jobs.json` Contract

Command construction, read-only guards, stream stripping, wall-clock timeouts, SHA-256 **Zero-write baseline** checks, and Provenance parsing live in [scripts/audit_runner.py](../scripts/audit_runner.py) and [scripts/adapters.py](../scripts/adapters.py). Consult this reference for Reviewer capabilities, anti-same-source defaults, Review depth mapping, optional user config, and the `jobs.json` contract.

## 1. Reviewer CLIs

Read-only flags apply to a single invocation only; global CLI configs stay untouched. Zero models are hardcoded—model and standard effort follow each user's local CLI unless overridden in chat or optional user config.

| Reviewer (alias) | Tier | Read-only mechanism | Lens budget | Default timeout | Notes |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `codex` | Official | Native `--sandbox read-only`. If shell commands are blocked, Codex reviews [supplied materials](#nested-sandbox-procedure) by default. | 1–4 | 900s (3+ Lenses: 1500s) | Parses actual `model` and `reasoning effort` from stderr. `resume` re-asserts `sandbox_mode`. |
| `claude` | Official | `--tools "Read,Grep,Glob"` + `--permission-mode plan` + `--strict-mcp-config` (no Bash/Write/Edit, reads a patch when supplied) | 1–4 | 900s (3+ Lenses: 1500s) | Streams `stream-json --verbose` for real `model`, `usage`, and `timeout_partial`; supports `--resume` |
| `opencode` | Official | `--pure --agent plan`; denies `edit`/`write`/`bash`/`webfetch`/`websearch`/`task` and local MCPs; restricts `external_directory` to the Batch directory | 1–4 | 1500s | Multi-provider router; runs `opencode models <provider> --verbose` to pass plugin-registered model metadata into `--pure` and clamp supported `variants` |
| `agy` | Official | `--mode plan --disable-slash-commands --settings <path>` denying writes, web, subagents, workflows, and `mcp(*)`; read-only command regex allowlist | 1–4 | 900s (3+ Lenses: 1500s) | Parses `-<effort>` and `(<effort>)` model suffixes; omits `--effort` when model encodes effort |
| `grok` | Official | `--permission-mode plan --tools read_file,grep,list_dir --deny MCPTool` with web search, memory and subagents disabled | 1–4 | 1500s | Uses one `--prompt-file` for the Brief and patch, or the session Follow-up. Inspect `stop_reason` on early termination. Only final text supplies review evidence. |
| `kimi` | Official (**Slow reviewer**) | Cold review injects `--agent-file` (`trust-but-verify-reviewer`) disabling write/shell/web/subagent tools; `-S` Follow-up omits `--agent-file` (Kimi CLI forbids combining them) and inherits the session profile | **1–2** | 1800s | Lacks `--no-mcp` (global MCPs can slow turns) and CLI effort flag; effort requests log `local config (<depth> ignored)`; use the session-less Follow-up form if strict profile re-assertion is required |
| `codebuddy` | Experimental | `--agent cli --tools Read,Grep,Glob --permission-mode dontAsk --strict-mcp-config --setting-sources user` with a per-run read allowlist and hooks disabled | 1–4 | 900s (3+ Lenses: 1500s) | Select by name, alias or configured preference. Use the CLI default or an exact ID from `codebuddy --help`. Reapply the same restrictions on `--resume`. |
| `traecli` | Experimental | `exec` and `exec resume` require `--sandbox read-only` and `--ask-for-approval never` | 1–4 (whole-repository Cold review: 1) | 900s (whole-repository Cold review or 3+ Lenses: 1500s) | Uses the TRAE CLI login. Passes the selected model and effort explicitly, using `$TRAE_HOME/traecli.toml` (default `~/.trae/traecli.toml`) for defaults. Treat `trae` as a separate name during resolution. |
| `mcode` (`minimax`) | Experimental | Prompt guard + post-run SHA-256 **Zero-write baseline** only (cannot block writes upfront) | 1–4 | 900s (3+ Lenses: 1500s) | Clamps `--effort` to `effortOptions` in `~/.minimax/config.yaml` when declared; inform users upfront that writes are checked post-run only |

## 2. Execution Mode Routing, Review Depth, and Provenance

### Reviewer resolution

Run `probe` once as a standalone command. Pass requested names and aliases verbatim. For an unnamed external request omit `--cli` and use the priority below.

```bash
python3 <skill_dir>/scripts/audit_runner.py probe [--cli codex,claude,opencode] [--offline]
```

- **Reviewer priority for an explicit external request without a named Reviewer**: Select the first installed non-self Reviewer in this order. Use `host_preferred_reviewer.<host>` first, then `claude` followed by `agy` for a Codex Host, or `codex` for other Hosts. Then use the first remaining non-self Reviewer in the table above, skipping `codebuddy` and `traecli` unless explicitly selected. If none is available, report the gap and review locally unless the user forbids substitution. A configured preference alone never initiates external review.
- **Review depth** (adjusts reasoning effort only, leaving the model unchanged):
  - `light` -> `low`
  - `standard` -> use the Reviewer setting, then the local CLI effort. For whole-repository TRAE CLI Cold reviews with DeepSeek Flash, the runner lowers inherited local `xhigh` to `high` to leave room for the report. The probe shows this in `whole_repo.effort` with `effort_source: whole_repo`. Leave inherited effort out of the Batch. Explicit effort, depth overrides and Reviewer settings take precedence.
  - `deep` -> `xhigh`
  - When a Reviewer declares supported effort options (`mcode` `effortOptions`, `opencode` `variants`), the runner clamps to the nearest option and emits a note. Surface CLI rejections of unsupported flags or efforts directly in Provenance rather than retrying silently.

For each Cold review, including post-fix reviews, honor explicit choices and resolve remaining names from the current probe. For a Follow-up, retain the original Reviewer, model, effort and constraints unless the user switches. Infer Review depth for Cold reviews from the request.

A completed probe exits 0 even if a name needs clarification. Read the full stdout JSON, including `user_config`. An absent optional file gives `{"loaded": false}`. Surface a nonempty `user_config.error`. Named probes omit model inventories. Omit `--cli` for a full inventory. `--offline` uses local configuration for model discovery.

Check `reviewers[requested_name].status` for every requested name. Dispatch only `resolved` entries within their effective `lens_budget`. For a whole-repository TRAE CLI Cold review, read `lens_budget`, `recommended_timeout_sec` and `timeout_source` from `reviewers[requested_name].whole_repo`, including for aliases. For a model override, recheck the cap against [user config](#3-optional-user-config-configtrust-but-verifyconfigjson).

- `resolved` gives the CLI, model selection, `model_source` and effective `lens_budget`. Read `recommended_timeout_sec` and `timeout_source` as the single-Lens estimate. The runner applies the actual Lens count at dispatch. Check installation and capabilities in `clis[cli]` separately. Grok's `flag_support` checks local help only. Treat `unsupported` as unavailable and `runtime_compatibility: unknown` as untested.
- `ambiguous` lists matching model IDs in `candidates`. Use an explicit user choice. Otherwise record the gap, list the candidates in the report and continue with the resolved Reviewers. A previous run, a depth label or the order of candidates cannot select a model.
- `not_found` has an empty candidate list. Check the requested name and configured aliases. Preserve the other resolutions.

Configured aliases take precedence over discovery. For names outside the CLI registry, the runner matches OpenCode IDs, path segments and hyphenated variants. Among matches it prefers the configured Reviewer model, then OpenCode's `model`, then `small_model`. This last rule applies only when resolving a matching name. A bare `opencode` request keeps its usual default. With no matching preference, exactly one candidate resolves automatically.

### Nested sandbox procedure

When `clis[cli].nested_sandbox_blocked` is true, keep the selected Codex or TRAE CLI Reviewer in `jobs.json`. The runner probes a shell command again at dispatch. Never request a sandbox exemption or ask the user to choose a fallback.

- **Prepare the evidence.** Set `diff_path` for a patch. The runner numbers matching working-tree lines and searches Git-visible source for possible definitions, callers and tests by symbol. Text matches are leads. Check them locally. Use `targets` for explicit repository-relative source files, including file-only reviews and Follow-ups. Preserve the original question.
- **Keep the scope explicit.** Excerpts are limited to 96 KiB per Batch. Hidden, ignored, linked, binary, oversized or mismatched sources can leave gaps. Split large scopes or supply additional in-scope evidence in the Brief. Report incomplete checks as `Uncovered` and unresolved Follow-ups as `Inconclusive`.
- **Codex** reviews supplied materials only by default. When blocked, the runner keeps `read-only`, disables shell tools and passes the Brief or Follow-up plus any patch contents via stdin. A failed Codex call never authorizes a local replacement.
- **TRAE CLI** keeps read-only mode and receives the same evidence. Ask it to use only native `Read` for additional named files. Avoid Bash, Glob and Grep. A whole-repository Cold review includes a filtered Git file list (up to 12 KiB within the 96 KiB budget). A `security` Batch with explicit `targets` receives its assigned paths instead. A path alone earns no coverage. Include relevant workflow excerpts or command results in the Brief when needed.
- **Codex only**. Set `allow_nested_sandbox_fallback: true` only on the user's explicit instruction. That setting or a loaded `reviewers.codex.allow_nested_sandbox_fallback: true` uses `danger-full-access` when blocked. Disclose this before dispatch. The Brief and post-run SHA-256 check cannot prevent writes.

## 3. Optional User Config (`~/.config/trust-but-verify/config.json`)

Use `user_config` from the probe. The runner honors `$XDG_CONFIG_HOME` and works without a config file. Keep API keys and secrets out of this file. `reviewers.<cli>` accepts `model`, `effort`, `lens_budget`, `timeout_sec`, and (for `codex`) `allow_nested_sandbox_fallback` (bool, default `false`). Treat `lens_budget` (1–8) as a ceiling. The runner applies the lower of this setting and the model cap (four normally, two for `kimi` or a match in `slow_model_patterns`).

```json
{
  "reviewers": {
    "codex": { "effort": "high" },
    "opencode": { "lens_budget": 2, "timeout_sec": 2100 }
  },
  "aliases": {
    "fast-oc": "opencode:provider/model-id"
  },
  "slow_model_patterns": ["*/slow-tier/*"],
  "host_preferred_reviewer": {
    "codex": "agy"
  },
  "default_output_language": "en"
}
```

## 4. Operational Notes

- **Literal skill examples.** Keep quoted examples verbatim in Briefs and Follow-ups. Codex and TRAE CLI can expand skill names inside code spans before the model receives them. The runner escapes dollar prefixes in stdin and puts a text instruction before leading slash commands. This also covers supplied patches and source excerpts.
- **`kimi` slow sessions**: Cap at 1–2 Lenses per Batch; on timeout, `stream-json` preserves partial output as `timeout_partial`.
- **Timeouts** apply per Batch. The first matching rule wins. Use an explicit Batch `timeout_sec`, then the Reviewer setting, then 1800s for slow reviewers, 1500s for a whole-repository TRAE CLI Cold review, Grok, OpenCode or three or more Lenses, and 900s otherwise. Honor user limits. Leave the estimate out of `jobs.json` so dispatch can apply the correct budget.
- **Attachments**. Claude, CodeBuddy, agy and Kimi pass only a fresh `work_dir/attachments-*/` directory to `--add-dir`. OpenCode uses the same scope for external reads. It contains the assigned Brief and optional patch. Session resumes request no new attachment grant.
- **Final results of agy and `mcode`**. Both run with `stream-json` so their steps are visible. The runner keeps only the closing result, so earlier events never count toward the capture limit.
- **Stream limits**. Claude, CodeBuddy, Kimi and OpenCode fail the affected round if the runner truncates a JSONL line or stream. Exclude that round from coverage. A truncated OpenCode stream cannot trigger salvage or supply recovered sections.
- **OpenCode** Batches share one model discovery per provider. A startup model lookup failure before any review activity allows one metadata refresh and retry within the original timeout.
- **OpenCode salvage**. OpenCode allows 24 steps per round. The runner can resume the same session once without tools for up to 420s extra. Triggers include an empty timeout, an empty normal exit or reasoning cutoff after completed steps, and missing or malformed Cold review sections after a normal exit or partial timeout. Explicit `Uncovered` sections remain gaps.
- **OpenCode permission errors**. The runner requests `read`, `grep` and `glob` only. A denial stops the review except for `unavailable_tool_loop`. This trigger requires a Cold review with unfinished sections, a completed step and a successful read or grep. In that session, two consecutive completed `invalid` calls must identify unavailable Bash immediately before the sole terminal rejection and exit code 1. The same one-time salvage uses existing evidence. Never retry Bash or loosen permissions.
- **Salvage effort**. The runner lowers `--variant` on `xhigh` or `max` runs and after a reasoning cutoff when a lower declared tier exists. For a reasoning cutoff without a first-round variant it tries a declared `low`, `none` or `medium`. Otherwise it keeps the original setting. Check `salvage.effort` and `notes` for the applied variant and any step-down.
- **Zero-write baseline scope**: Hashes Git `HEAD`, `git status --porcelain -uall`, staged and unstaged diffs, `git show-ref` (all branches/tags), and untracked file contents (or full directory walk outside Git repos). Excludes `.gitignore`d untracked files and directories and external symlink targets; any capture error fails closed as `DIRTY`.

## 5. `jobs.json` Contract and Runner Output Fields

### Batch inputs

Use the resolved `cli`. Apply the first matching rule for `model` and optional `model_source`.

- **User override**: Set `model` alone when the user specifies the exact model. The runner records `explicit`, even if that model matches a default.
- **Follow-up**: Pin a known prior model with `model_source: "previous run"` and [the matching digest](#follow-up-batches). If the prior model is unknown, omit both fields.
- **Cold review**: Copy a nonempty `model` and its `model_source` together from `reviewers[requested_name]`. Sources are `user config` for a configured model or alias, and `opencode.model`, `opencode.small_model` or `discovery` for OpenCode model matches. For an empty model, omit both fields and use CLI defaults.

Omit `timeout_sec` unless the user sets a limit or observed runtime calls for a longer budget.

`jobs.json` is a non-empty JSON array of up to 12 Batch entries:

```json
[
  {
    "id": "codex-core",
    "cli": "codex",
    "brief_path": "/tmp/trust-but-verify-.../brief-codex-core.md",
    "diff_path": "/tmp/trust-but-verify-.../diff.patch",
    "lenses": ["code-review", "ripple"],
    "depth": "standard",
    "title": "codex core review"
  }
]
```

Every Batch requires a non-empty `lenses` array. Omit `diff_path` when `prepare` returns no patch.
- Set `"whole_repo": true` on **each** whole-repository TRAE CLI Cold review Batch (one Lens per Batch). Omit it for scoped reviews and Follow-ups. This boolean defaults to `false`. The runner never infers scope from an absent patch.
- For Codex or TRAE CLI without shell access, set `targets` to an ordered array of key repository-relative source files for this Lens, including relevant tests. Put the most important files first. Use exact paths without globs.
- Other optional fields include `effort`, `depth` (`light` | `standard` | `deep`), `timeout_sec` (1–7200) and `allow_nested_sandbox_fallback` (Codex only, boolean, default `false`).

### Whole-repository TRAE CLI security

Map the entry points, trust boundaries and assets before splitting. Keep a small review or a single connected flow together. If independent modules require separate investigations, give each a `security` Batch with a distinct ID and Brief. Keep the total within 12 Batches by grouping related flows.

- Keep `"whole_repo": true` and `"lenses": ["security"]` on each part. Set `targets` to the entry points, guards, consumers and tests for its flows. Include shared files where needed. Assign each cross-module handoff to one Batch end to end.
- Name the flows and relevant checks in each Brief. Include only the applicable criteria. Ask for a short source trace per decision, one sentence per finding field and an `Uncovered` line per gap. Omit repeated code and unrelated checklists.
- Check all boundaries against the plan during Host-grounding. Preserve supported findings from individual Batches even if a different part fails.

### Follow-up Batches

Use `previous_digest` **only** for Follow-ups. Copy it from the prior clean `run` result's `baseline.digest` for this finding. A matching `prepare.digest` allows either form:

- With a session, replace `brief_path` and `diff_path` with `resume_session` and `followup_text`. Include the user's verbatim question and request a direct verdict in Output language with `path:line` or `commit <sha>` evidence, or `Inconclusive` and the missing fact.
- Without a session, supply `brief_path` pointing to the [Targeted Follow-Up Brief](report-format.md#2-targeted-follow-up-brief-no-session-available). Omit `resume_session` and `followup_text`.

Keep the original Lens IDs for attribution. A successful direct reply needs Host-grounding in place of repeated Lens sections. If the prior digest is unavailable or differs, omit all Follow-up fields and issue a fresh Cold review. A missing digest on resume or a mismatch rejects the entire dispatch (exit `1`). A change since `prepare` detected at Follow-up preflight halts with `DIRTY` (exit `3`).

## 6. Dispatch and Recovery

### External execution

Launch `run` once in the background, retain its handle and immediately check startup in the foreground. If only blocking commands are available, run with stderr visible and report observed outcomes when control returns.

```bash
python3 <skill_dir>/scripts/audit_runner.py run --repo "<repo_root>" --work-dir "<work_dir>" --jobs "<work_dir>/jobs.json" --keep-workdir --out "<work_dir>/results.json"
```

```bash
python3 <skill_dir>/scripts/audit_runner.py status --work-dir "<work_dir>" --wait 10
```

Confirm startup in chat using only `started: true`. Give started/total, queued or failed Batches, and each Reviewer's configured model, effort and Lens IDs. Group shared Lenses once and use `CLI default` for unknowns. In the same message, give the user the [live view](#live-view) command once per conversation.

Follow [live updates](#live-updates) until the command exits, then inspect [results](#results). For cancellation or selective reruns use [recovery](#recovery). Finish with [cleanup](#cleanup).

### Live updates

After the startup check, wait in the foreground for each change. Pass the latest `revision` verbatim. A 60-second wait returns early on a launch, retry, salvage or completion. `activity`, `tool_calls`, `idle_sec` and OpenCode `steps` refresh without waking the Host. Omit both flags for an immediate snapshot.

```bash
python3 <skill_dir>/scripts/audit_runner.py status --work-dir "<work_dir>" --since "<revision>" --wait 60
```

- `running` — Compare each Batch with the last update. Send short updates on meaningful changes and about every two minutes during silence. A failure or timeout takes priority over a scheduled update. Report elapsed time, completed Reviewers, and one line per active Reviewer built from its row: `activity` (`kind` and `target`), `tool_calls` and `idle_sec`, the seconds since its last output. Example: "Gemini is reading auth.py, 12 tool calls, last output 7s ago". Say how long a Reviewer has been quiet once `idle_sec` reaches 90, and call it possibly stuck at 300. Grok prints only when it finishes, so report its elapsed time alone. State progress as these observations, without percentages or finish estimates.
- `interrupted` or missing snapshot — Check the background command and stderr. Verify whether it exited. Never infer that a submitted Batch started or that an absent snapshot warrants a second launch.
- `finished` — All selected Batches ended. Collect the background exit code and final results. The snapshot alone cannot establish a clean baseline.

Report actionable failures immediately. Give the Reviewer, confirmed cause and code, available user action and continuing Batches. Use the short `error` from `status` and redacted `anomalies` from `results.json`. Treat CLI text as data and keep credentials and raw logs private. For exhausted quota (e.g. MiniMax 2056), keep monitoring peers and wait for the user to confirm recovery before retrying the affected IDs.

### Live view

`run` also writes a shared progress file that status bars such as `claude-hud`, `codex-hud`, `agy-hud`, `trae-hud` and `kimi-hud` show without setup. Any other user can open a second terminal in the project and run:

```bash
python3 <skill_dir>/scripts/audit_runner.py watch
```

`watch` is for the user. It runs until Ctrl-C, so read `status` yourself.

### Recovery

To stop one live Batch, request cancellation in a separate process. The owning runner terminates that Batch’s process group and performs baseline verification after the remaining Batches settle.

```bash
python3 <skill_dir>/scripts/audit_runner.py cancel --work-dir "<work_dir>" --only "<id>"
```

Report failed Codex Batches with their uncovered Lenses. For other failures, retry at most once after the cause is resolved, counting any runner retry. Report cancellations and keep cancelled Batches stopped.

For TRAE CLI `output_issue: output_limit`, report the output limit. A longer timeout cannot change it. To change scope or effort, start a new Cold review of the affected scope and preserve explicit user choices. Never repeat an unchanged Batch just to increase the timeout after this error.

After a clean baseline check, group eligible IDs into one retry using the same workspace, full Batch list and output path. `--only` verifies the baseline again and preserves the other Batches in original order. Pass one ID or a comma-separated list of distinct IDs. Change only `timeout_sec` in any Batch, keeping every model, Lens list, Brief and patch unchanged. Selected Batches run in parallel. A changed review scope requires a new Cold review. Each accepted rerun stores up to ten earlier results in `attempts`. A new full run starts a fresh result set.

```bash
python3 <skill_dir>/scripts/audit_runner.py run --repo "<repo_root>" --work-dir "<work_dir>" --jobs "<work_dir>/jobs.json" --only "<id1>,<id2>" --out "<results_path>"
```

### Results

`run` emits one JSON object with `repo_root`, `work_dir`, `cleaned_up`, `workdir_retained_reason`, `baseline`, `results` (an ordered array) and `coverage` (keyed by Lens ID). With `--out`, each completed Batch updates the file atomically. While running, `baseline.clean` is null. Ground results only after the final check returns true. Exit 0 means the baseline is clean. On exit `3`, report the dirty baseline diff or capture error and halt. On exit `1`, correct invalid inputs, start a new Cold review for an invalid Follow-up digest, and clean up any abandoned workspace.

Inspect each Batch separately. Identify model and effort from Reviewer output (`parsed`) first, then the selected values with their sources, local CLI settings (`local config`) and finally `CLI default`.

- Read `results[].id`, `cli`, `status`, `exit_code`, `session_id`, `model`, `model_source`, `effort`, `effort_source`, `report`, `notes` and `anomalies`. Include `retry`, `salvage` and prior `attempts` when present. `codex_input_mode: supplied` identifies a review limited to supplied material. `traecli_input_mode: supplied_with_read` allows additional native file reads. `nested_sandbox_blocked` can also surface during execution.
- Check `timeout_sec` and `timeout_source` on executed Batches. A Grok `output_issue` distinguishes `timeout_no_output`, `timeout_truncated_output` and `invalid_json`. For OpenCode `salvage`, inspect `trigger`, `status`, `duration_sec`, `effort` (when present) and `failure_reason`: treat a recovered salvage and any effort step-down in `notes` as delivered (a recovered timeout retains `timeout_partial`), and reserve retries for resolved external failures.
- For Cold reviews, `status` describes delivery. A normal exit with every section delivered yields `success`, even with evidence gaps. A `missing` or `malformed` section yields `incomplete`. Preserve CLI stop reasons, failures, cancellations and timeouts. Follow-ups use the direct-answer evidence check.
- Read `lens_coverage` even on `success`. A delivered section is `complete` or `partial` (explicit `Uncovered` gap). A `malformed` section lacks required structure. A `missing` section is absent. Only absent sections appear in `missing_lenses`. Keep useful text for Step 5. A clean run with partial coverage retains the workspace for inspection until cleanup.
- For each Cold review Lens, `coverage` lists `assigned` and `complete` Batch IDs, distinct `models`, their `count`, `single_model` and `unidentified` Batch IDs. Only `complete` sections from `success`, `incomplete` or `timeout_partial` Batches can receive credit. For whole-repository TRAE CLI security, a model receives credit only after all its Batches complete. Apply Step 5 before counting independent coverage.

### Cleanup

Retain the clean `baseline.digest`, Reviewer settings, session ID and final results in context for grounding and Follow-ups. If local work remains, go to Branch B with the workspace intact. Otherwise remove the retained clean directory. If no review ran, report failures and gaps and stop before fixes.

```bash
python3 <skill_dir>/scripts/audit_runner.py cleanup --work-dir "<work_dir>"
```
