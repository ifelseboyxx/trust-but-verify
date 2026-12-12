# Reviewer Adapters and `jobs.json` Contract

Command construction, read-only guards, stream stripping, wall-clock timeouts, SHA-256 **Zero-write baseline** checks, and Provenance parsing live in [scripts/audit_runner.py](../scripts/audit_runner.py) and [scripts/adapters.py](../scripts/adapters.py). Consult this reference for Reviewer capabilities, anti-same-source defaults, Review depth mapping, optional user config, and the `jobs.json` contract.

## 1. Seven Reviewer CLIs

Read-only flags apply to a single invocation only; global CLI configs stay untouched. Zero models are hardcoded—model and standard effort follow each user's local CLI unless overridden in chat or optional user config.

| Reviewer (alias) | Tier | Read-only mechanism | Lens budget | Default timeout | Notes |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `codex` | Official | Native `--sandbox read-only`; fails closed on nested Seatbelt block unless outer Host sandbox is bypassed (preferred) or `allow_nested_sandbox_fallback: true` is set in job or user config | 1–4 | 600s (`xhigh` or >= 3 Lenses: 900s) | Parses actual `model` and `reasoning effort` from stderr; `resume` re-asserts `sandbox_mode`; fallback relies on post-run SHA-256 gate when outer sandbox is writable |
| `claude` | Official | `--tools "Read,Grep,Glob"` + `--permission-mode plan` + `--strict-mcp-config` (no Bash/Write/Edit, reads a patch when supplied) | 1–4 | 600s (`xhigh`: 900s) | Streams `stream-json --verbose` for real `model`, `usage`, and `timeout_partial`; supports `--resume` |
| `opencode` | Official | `--pure --agent plan`; denies `edit`/`write`/`bash`/`webfetch`/`websearch`/`task` and local MCPs; restricts `external_directory` to job dir | 1–4 | 600s (+180s tool-free salvage on 0-byte timeout/exit) | Multi-provider router; runs `opencode models <provider> --verbose` to pass plugin-registered model metadata into `--pure` and clamp supported `variants` |
| `agy` | Official | `--mode plan --disable-slash-commands --settings <path>` denying writes, web, subagents, workflows, and `mcp(*)`; read-only command regex allowlist | 1–4 | 600s (`xhigh`: 900s) | Parses `-<effort>` and `(<effort>)` model suffixes; omits `--effort` when model encodes effort |
| `grok` | Official | `--permission-mode plan --disable-web-search --no-subagents --no-memory --disallowed-tools ...` | 1–4 | 600s (`xhigh`: 900s) | Supports `--reasoning-effort` and `-r <session_id>` |
| `kimi` | Official (**Slow reviewer**) | Cold review injects `--agent-file` (`trust-but-verify-reviewer`) disabling write/shell/web/subagent tools; `-S` Follow-up omits `--agent-file` (Kimi CLI forbids combining them) and inherits the session profile | **1–2** | 600s | Lacks `--no-mcp` (global MCPs can slow turns) and CLI effort flag; effort requests log `local config (<depth> ignored)`; use the session-less Follow-up form if strict profile re-assertion is required |
| `mcode` (`minimax`) | Experimental | Prompt guard + post-run SHA-256 **Zero-write baseline** only (cannot block writes upfront) | 1–4 | 600s (`xhigh`: 900s) | Clamps `--effort` to `effortOptions` in `~/.minimax/config.yaml` when declared; inform users upfront that writes are checked post-run only |

## 2. Execution Mode Routing, Review Depth, and Provenance

- **Execution mode routing**:
  - **Multi-agent mode (`cross-agent`, recommended when available)**: Recommend a non-self Reviewer first (never the Host agent's own CLI):
    - Host is **Codex** -> recommend `claude` first (fallback `agy`).
    - Host is **Claude Code** or any other CLI (`agy`, `opencode`, `kimi`, `mcode`, `grok`, etc.) -> recommend `codex` first (fallback another installed non-self Reviewer).
    - Honor `host_preferred_reviewer.<host>` from optional user config first when set to a non-self Reviewer.
  - **Local mode (`local-subagent` or `local-inline`)**: When `probe` finds no non-self external Reviewer CLI (for example, a Codex-only or Claude-Code-only setup) or the user asks for a local review, run directly inside the Host agent—preferring a fresh read-only native subagent (`local-subagent`) and falling back to inline read-only (`local-inline`), then closing with `audit_runner.py verify` for the SHA-256 Zero-write baseline. Skip spawning a nested copy of the Host's own CLI unless the user explicitly requested it.
- **Review depth** (adjusts reasoning effort only, leaving the model unchanged):
  - `light` -> `low`
  - `standard` -> omit effort flag (follow user/local CLI config)
  - `deep` -> `xhigh` (uses 900s timeout)
  - When a Reviewer declares supported effort options (`mcode` `effortOptions`, `opencode` `variants`), the runner clamps to the nearest option and emits a note. Surface CLI rejections of unsupported flags or efforts directly in Provenance rather than retrying silently.
- **Provenance precedence** (populate strictly from observed sources in order):
  1. `parsed` — parsed directly from Reviewer output/stream
  2. `explicit` — specified explicitly in the conversation
  3. `user config` — loaded from optional `~/.config/trust-but-verify/config.json`
  4. `local config` — probed from the Reviewer's own config file
  5. `CLI default` — literal fallback when none of the above exists

### Nested sandbox procedure

When dispatching `codex` from a Host agent whose shell runs inside an outer sandbox (causing `probe` to report `nested_sandbox_blocked: true`), run `audit_runner.py run` outside the Host's outer sandbox first (via the Host's single-command sandbox exemption/escalation) so `codex` executes inside its native `--sandbox read-only`. Only when the outer sandbox cannot be bypassed—and `reviewers.codex.allow_nested_sandbox_fallback` is not enabled in user config—ask once per conversation whether to set `allow_nested_sandbox_fallback: true` (honestly noting that a writable outer sandbox relies on the Brief + post-run SHA-256 gate rather than upfront write blocking) or switch Reviewers, then reuse that decision for the rest of the conversation.

## 3. Optional User Config (`~/.config/trust-but-verify/config.json`)

Optional (also checks `$XDG_CONFIG_HOME/trust-but-verify/config.json`); omit for zero-config operation. Keep API keys and secrets out of this file. `reviewers.<cli>` accepts `model`, `effort`, `lens_budget`, `timeout_sec`, and (for `codex`) `allow_nested_sandbox_fallback` (bool, default `false`). Treat `lens_budget` (1–8) as a ceiling. The runner applies the lower of this setting and the model cap (four normally, two for `kimi` or a match in `slow_model_patterns`). Use the effective `probe` value for the default model. Recheck the cap for explicit models or aliases before splitting Batches.

```json
{
  "reviewers": {
    "codex": { "effort": "high" },
    "opencode": { "lens_budget": 2, "timeout_sec": 600 }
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
- **`opencode` attachment isolation and salvage**: The Brief and any supplied `diff.patch` are staged inside `work_dir/oc-<job_id>/` and passed via `-f`, denying `external_directory` globally except for that job folder. On round-1 timeout or zero-byte exit after tool steps, a 180s tool-free salvage round runs on the same session.
- **Zero-write baseline scope**: Hashes Git `HEAD`, `git status --porcelain -uall`, staged and unstaged diffs, `git show-ref` (all branches/tags), and untracked file contents (or full directory walk outside Git repos). Excludes `.gitignore`d directories and external symlink targets; any capture error fails closed as `DIRTY`.

## 5. `jobs.json` Contract and Runner Output Fields

Run `python3 <skill_dir>/scripts/audit_runner.py --help` for full subcommand flags (`probe`, `prepare`, `run`, `verify`, `cleanup`).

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

Every Batch requires a non-empty `lenses` array. Omit `diff_path` when `prepare` returns no patch. Optional fields include `model`, `effort`, `depth` (`light` | `standard` | `deep`), `timeout_sec` (1–3600) and `allow_nested_sandbox_fallback` (boolean, default `false`).

### Follow-up Batches

Use `previous_digest` **only** for Follow-ups. Copy it from the prior clean `run` result's `baseline.digest` for this finding. A matching `prepare.digest` allows either form:

- With a session, replace `brief_path` and `diff_path` with `resume_session` and `followup_text`. Include the user's verbatim question and request a direct verdict in Output language with `path:line` or `commit <sha>` evidence, or `Inconclusive` and the missing fact.
- Without a session, supply `brief_path` pointing to the [Targeted Follow-Up Brief](report-format.md). Omit `resume_session` and `followup_text`.

Keep the original Lens IDs for attribution. A successful direct reply needs Host-grounding in place of repeated Lens sections. If the prior digest is unavailable or differs, omit all Follow-up fields and issue a fresh Cold review. A missing digest on resume or a mismatch rejects the entire dispatch (exit `1`). A change since `prepare` detected at Follow-up preflight halts with `DIRTY` (exit `3`).

### Results

Check `baseline.clean`, `cleaned_up` and `workdir_retained_reason` at the top level. Per Batch, inspect `status`, `anomalies`, `salvage`, `missing_lenses`, and the model and effort with their sources. `success` describes execution. A missing or incomplete Lens section still counts as uncovered.
