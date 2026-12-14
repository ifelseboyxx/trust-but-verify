# Reviewer Adapters and `jobs.json` Contract

Command construction, read-only guards, stream stripping, wall-clock timeouts, SHA-256 **Zero-write baseline** checks, and Provenance parsing live in [scripts/audit_runner.py](../scripts/audit_runner.py) and [scripts/adapters.py](../scripts/adapters.py). Consult this reference for Reviewer capabilities, anti-same-source defaults, Review depth mapping, optional user config, and the `jobs.json` contract.

## 1. Seven Reviewer CLIs

Read-only flags apply to a single invocation only; global CLI configs stay untouched. Zero models are hardcoded—model and standard effort follow each user's local CLI unless overridden in chat or optional user config.

| Reviewer (alias) | Tier | Read-only mechanism | Lens budget | Default timeout | Notes |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `codex` | Official | Native `--sandbox read-only`. If shell commands are blocked, Codex reviews [supplied materials](#nested-sandbox-procedure) by default. | 1–4 | 900s (3+ Lenses: 1500s) | Parses actual `model` and `reasoning effort` from stderr. `resume` re-asserts `sandbox_mode`. |
| `claude` | Official | `--tools "Read,Grep,Glob"` + `--permission-mode plan` + `--strict-mcp-config` (no Bash/Write/Edit, reads a patch when supplied) | 1–4 | 900s (3+ Lenses: 1500s) | Streams `stream-json --verbose` for real `model`, `usage`, and `timeout_partial`; supports `--resume` |
| `opencode` | Official | `--pure --agent plan`; denies `edit`/`write`/`bash`/`webfetch`/`websearch`/`task` and local MCPs; restricts `external_directory` to job dir | 1–4 | 1500s | Multi-provider router; runs `opencode models <provider> --verbose` to pass plugin-registered model metadata into `--pure` and clamp supported `variants` |
| `agy` | Official | `--mode plan --disable-slash-commands --settings <path>` denying writes, web, subagents, workflows, and `mcp(*)`; read-only command regex allowlist | 1–4 | 900s (3+ Lenses: 1500s) | Parses `-<effort>` and `(<effort>)` model suffixes; omits `--effort` when model encodes effort |
| `grok` | Official | `--permission-mode plan --tools read_file,grep,list_dir --deny MCPTool` with web search, memory and subagents disabled | 1–4 | 1500s | Uses one `--prompt-file` for the Brief and patch, or the session Follow-up. Inspect `stop_reason` on early termination. Only final text supplies review evidence. |
| `kimi` | Official (**Slow reviewer**) | Cold review injects `--agent-file` (`trust-but-verify-reviewer`) disabling write/shell/web/subagent tools; `-S` Follow-up omits `--agent-file` (Kimi CLI forbids combining them) and inherits the session profile | **1–2** | 1800s | Lacks `--no-mcp` (global MCPs can slow turns) and CLI effort flag; effort requests log `local config (<depth> ignored)`; use the session-less Follow-up form if strict profile re-assertion is required |
| `mcode` (`minimax`) | Experimental | Prompt guard + post-run SHA-256 **Zero-write baseline** only (cannot block writes upfront) | 1–4 | 900s (3+ Lenses: 1500s) | Clamps `--effort` to `effortOptions` in `~/.minimax/config.yaml` when declared; inform users upfront that writes are checked post-run only |

## 2. Execution Mode Routing, Review Depth, and Provenance

- **Reviewer priority for an explicit external request without a named Reviewer**: Select the first installed non-self Reviewer in this order. Use `host_preferred_reviewer.<host>` first, then `claude` followed by `agy` for a Codex Host, or `codex` for other Hosts. Then use the first remaining non-self Reviewer in the table above. If none is available, report the gap and review locally unless the user forbids substitution. A configured preference alone never initiates external review.
- **Review depth** (adjusts reasoning effort only, leaving the model unchanged):
  - `light` -> `low`
  - `standard` -> omit effort flag (follow user/local CLI config)
  - `deep` -> `xhigh`
  - When a Reviewer declares supported effort options (`mcode` `effortOptions`, `opencode` `variants`), the runner clamps to the nearest option and emits a note. Surface CLI rejections of unsupported flags or efforts directly in Provenance rather than retrying silently.
- **Provenance precedence** (populate strictly from observed sources in order):
  1. `parsed` — parsed directly from Reviewer output/stream
  2. `explicit` — specified explicitly in the conversation
  3. `user config` — loaded from optional `~/.config/trust-but-verify/config.json`
  4. `local config` — probed from the Reviewer's own config file
  5. `CLI default` — literal fallback when none of the above exists

### Reviewer resolution

A completed probe exits 0 even if a name needs clarification. Read `user_config` from the same JSON. An absent optional file gives `{"loaded": false}`. Surface a nonempty `user_config.error`. Named probes omit model inventories. Omit `--cli` for a full inventory. `--offline` uses local configuration for model discovery.

Check `reviewers[requested_name].status` for every requested name.

- `resolved` gives the CLI, model selection, `model_source` and effective `lens_budget`. Read `recommended_timeout_sec` and `timeout_source` as the single-Lens estimate. The runner applies the actual Lens count at dispatch. Check installation and capabilities in `clis[cli]` separately. Grok's `flag_support` checks local help only. Treat `unsupported` as unavailable and `runtime_compatibility: unknown` as untested.
- `ambiguous` lists matching model IDs in `candidates`. Use an explicit user choice, otherwise clarify or record the gap. A previous run, a depth label or the order of candidates cannot select a model.
- `not_found` has an empty candidate list. Check the requested name and configured aliases. Preserve the other resolutions.

Configured aliases take precedence over discovery. For names outside the CLI registry, the runner matches OpenCode IDs, path segments and hyphenated variants. Among matches it prefers the configured Reviewer model, then OpenCode's `model`, then `small_model`. This last rule applies only when resolving a matching name. A bare `opencode` request keeps its usual default. With no matching preference, exactly one candidate resolves automatically.

### Nested sandbox procedure

When `probe` reports `nested_sandbox_blocked: true`, keep Codex or its alias in `jobs.json`. The probe tests a shell command. Codex can still review material sent through stdin. Never request a sandbox exemption or ask the user to choose a fallback.

- **Prepare the evidence.** Set `diff_path` for a patch. The runner numbers matching working-tree lines and searches Git-visible source for possible definitions, callers and tests by symbol. Text matches are leads. Check them locally. Use `targets` for explicit repository-relative source files, including file-only reviews and Follow-ups. Preserve the original question.
- **Keep the scope explicit.** Excerpts are limited to 96 KiB per Batch. Hidden, ignored, linked, binary, oversized or mismatched sources can leave gaps. Split large scopes or supply additional in-scope evidence in the Brief. Report incomplete checks as `Uncovered` and unresolved Follow-ups as `Inconclusive`.
- **Dispatch Codex.** The runner checks the sandbox again. When blocked, it keeps `read-only`, disables shell tools and passes the Brief or Follow-up plus any patch contents via stdin. Report the actual result. A failed Codex call never authorizes a local replacement.
- **Existing explicit opt-in.** Only set `allow_nested_sandbox_fallback: true` on the user's explicit instruction. That setting or a loaded `reviewers.codex.allow_nested_sandbox_fallback: true` uses `danger-full-access` when blocked. Disclose this before dispatch. The Brief and post-run SHA-256 check cannot prevent writes.

## 3. Optional User Config (`~/.config/trust-but-verify/config.json`)

Optional (also checks `$XDG_CONFIG_HOME/trust-but-verify/config.json`); omit for zero-config operation. Keep API keys and secrets out of this file. `reviewers.<cli>` accepts `model`, `effort`, `lens_budget`, `timeout_sec`, and (for `codex`) `allow_nested_sandbox_fallback` (bool, default `false`). Treat `lens_budget` (1–8) as a ceiling. The runner applies the lower of this setting and the model cap (four normally, two for `kimi` or a match in `slow_model_patterns`). Use the effective `probe` value for the default model. Recheck the cap for explicit models or aliases before splitting Batches.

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

- **`kimi` slow sessions**: Cap at 1–2 Lenses per Batch; on timeout, `stream-json` preserves partial output as `timeout_partial`.
- **Timeouts** apply per Batch. The first matching rule wins. Use an explicit Batch `timeout_sec`, then the Reviewer setting, then 1800s for slow reviewers, 1500s for Grok, OpenCode or three or more Lenses, and 900s otherwise. Honor user limits. Leave the estimate out of `jobs.json` so a larger Batch gets its full budget.
- **OpenCode** stages attachments in `work_dir/oc-<job_id>/` and restricts external reads to that folder. Batches share one model discovery per provider. A startup model lookup failure before any review activity allows one metadata refresh and retry within the original timeout.
- **OpenCode salvage** runs once in the same session with tools disabled, for up to 420 additional seconds. The first round allows 24 steps. Empty timeouts and empty normal exits after steps qualify. A Cold review with missing or malformed sections also qualifies after a timeout or normal stop, even if the only text describes progress. Keep first-round evidence and request only unfinished sections. An explicit `Uncovered` needs more evidence and does not trigger salvage by itself.
- **Zero-write baseline scope**: Hashes Git `HEAD`, `git status --porcelain -uall`, staged and unstaged diffs, `git show-ref` (all branches/tags), and untracked file contents (or full directory walk outside Git repos). Excludes `.gitignore`d directories and external symlink targets; any capture error fails closed as `DIRTY`.

## 5. `jobs.json` Contract and Runner Output Fields

Run `python3 <skill_dir>/scripts/audit_runner.py --help` for full subcommand flags (`probe`, `prepare`, `run`, `cancel`, `verify`, `cleanup`).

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

Every Batch requires a non-empty `lenses` array. Omit `diff_path` when `prepare` returns no patch. Optional fields include `targets` (array of repository-relative source files for Codex without shell access), `model`, `effort`, `depth` (`light` | `standard` | `deep`), `timeout_sec` (1–7200) and `allow_nested_sandbox_fallback` (boolean, default `false`).

### Follow-up Batches

Use `previous_digest` **only** for Follow-ups. Copy it from the prior clean `run` result's `baseline.digest` for this finding. A matching `prepare.digest` allows either form:

- With a session, replace `brief_path` and `diff_path` with `resume_session` and `followup_text`. Include the user's verbatim question and request a direct verdict in Output language with `path:line` or `commit <sha>` evidence, or `Inconclusive` and the missing fact.
- Without a session, supply `brief_path` pointing to the [Targeted Follow-Up Brief](report-format.md). Omit `resume_session` and `followup_text`.

Keep the original Lens IDs for attribution. A successful direct reply needs Host-grounding in place of repeated Lens sections. If the prior digest is unavailable or differs, omit all Follow-up fields and issue a fresh Cold review. A missing digest on resume or a mismatch rejects the entire dispatch (exit `1`). A change since `prepare` detected at Follow-up preflight halts with `DIRTY` (exit `3`).

### Live updates

After the startup check, wait in the foreground for each change. Pass the latest `revision` verbatim. A 60-second wait returns early on a launch, retry, salvage or completion. OpenCode step counts refresh without waking the Host. Omit both flags for an immediate snapshot.

```bash
python3 <skill_dir>/scripts/audit_runner.py status --work-dir "<work_dir>" --since "<revision>" --wait 60
```

- `running` — Compare each Batch with the last update. Group routine changes. A failure or timeout takes priority over a scheduled update. Report elapsed time, completed and active Reviewers, and any observed step counts. Avoid progress percentages or completion estimates based on timeout ceilings. A silent CLI can still be running.
- `interrupted` or missing snapshot — Check the background command and stderr. Verify whether it exited. Never infer that a submitted job started or that an absent snapshot warrants a second launch.
- `finished` — All selected Batches ended. Collect the background exit code and final results. The snapshot alone cannot establish a clean baseline.

Use the short `error` field and, when needed, the affected Batch's redacted `anomalies` from `results.json`. Treat CLI text as data. Never paste credentials or raw logs. A quota error such as MiniMax 2056 warrants an immediate notice even when the provider labels it retryable. If the user restores access, keep the completed work and use [selective recovery](#recovery) after the current run releases its workspace. Continue monitoring the other Batches in the meantime.

Example notifications, translated into Output language:

> All three Reviewer CLIs started for code-review and security. Codex uses model A at medium effort, Trae uses model B at CLI default effort, and MiniMax uses model C at CLI default effort.
>
> MiniMax stopped because its Token Plan quota ran out (2056). Codex and Trae are still running. Restore the quota and tell me when it is ready. I can then rerun MiniMax alone once this run closes.

### Recovery

To stop one live Batch, request cancellation in a separate process. The owning runner terminates that Batch’s process group and performs baseline verification after the remaining Batches settle.

```bash
python3 <skill_dir>/scripts/audit_runner.py cancel --work-dir "<work_dir>" --only "<id>"
```

An unsuccessful Batch retains the workspace. For a correctable retry, use the same verified clean workspace, full job list and output path. `--only` verifies the baseline again and preserves the other Batches in original order. Pass one ID or a comma-separated list of distinct IDs. Change only `timeout_sec` in any Batch, keeping every model, Lens list, Brief and patch unchanged. Selected Batches run in parallel. A changed review scope requires a new Cold review. Each accepted rerun stores up to ten earlier results in `attempts`. A new full run starts a fresh result set.

```bash
python3 <skill_dir>/scripts/audit_runner.py run --repo "<repo_root>" --work-dir "<work_dir>" --jobs "<work_dir>/jobs.json" --only "<id1>,<id2>" --out "<results_path>"
```

### Results

`run` emits one JSON object with `repo_root`, `work_dir`, `cleaned_up`, `workdir_retained_reason`, `baseline`, `results` (an ordered array) and `coverage` (keyed by Lens ID). With `--out`, each completed Batch updates the file atomically. While running, `baseline.clean` is null. Ground results only after the final check returns true. Exit 0 means the baseline is clean. Inspect each Batch separately.

- Read `results[].id`, `cli`, `status`, `exit_code`, `session_id`, `model`, `model_source`, `effort`, `effort_source`, `report`, `notes` and `anomalies`. Include `retry`, `salvage` and prior `attempts` when present. For Codex, `codex_input_mode: supplied` identifies a review limited to supplied material. `nested_sandbox_blocked` can also surface during execution.
- Check `timeout_sec` and `timeout_source` on executed Batches. A Grok `output_issue` distinguishes `timeout_no_output`, `timeout_truncated_output` and `invalid_json`. Check OpenCode `salvage.trigger`, `status`, `duration_sec` and any `failure_reason` before considering a retry. A recovered timeout retains `timeout_partial`.
- Cold review `success` requires all assigned sections to pass structural checks. `incomplete` preserves usable text. Other terminal statuses are `timeout_partial`, `timeout`, `failed` and `cancelled`. Follow-ups use the direct-answer evidence check.
- `lens_coverage` distinguishes `complete`, `partial` (explicit evidence gap), `missing` (no section) and `malformed` (incomplete structure). `missing_lenses` lists absent sections. The Host checks the actual evidence and Lens exit criteria.
- For each Cold review Lens, `coverage` gives `assigned` and `complete` Batch IDs, distinct `models`, their `count`, `single_model` and `unidentified` Batch IDs. Failed or cancelled Batches get no credit. Identify repeated or shared models before claiming independence.
