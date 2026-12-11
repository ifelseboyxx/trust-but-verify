# Reviewer Adapters and `jobs.json` Contract

Command construction, read-only guards, stream stripping, wall-clock timeouts, SHA-256 **Zero-write baseline** checks, and Provenance parsing live in [scripts/audit_runner.py](../scripts/audit_runner.py) and [scripts/adapters.py](../scripts/adapters.py). Consult this reference for Reviewer capabilities, anti-same-source defaults, Review depth mapping, optional user config, and the `jobs.json` contract.

## 1. Seven Reviewer CLIs

Read-only flags apply to a single invocation only; global CLI configs stay untouched. Zero models are hardcoded—model and standard effort follow each user's local CLI unless overridden in chat or optional user config.

| Reviewer (alias) | Tier | Read-only mechanism | Lens budget | Default timeout | Notes |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `codex` | Official | Native `--sandbox read-only`; fails closed on nested Seatbelt block unless outer Host sandbox is bypassed (preferred) or `allow_nested_sandbox_fallback: true` is set in job or user config | 1–4 | 600s (`xhigh` or >= 3 Lenses: 900s) | Parses actual `model` and `reasoning effort` from stderr; `resume` re-asserts `sandbox_mode`; fallback relies on post-run SHA-256 gate when outer sandbox is writable |
| `claude` | Official | `--tools "Read,Grep,Glob"` + `--permission-mode plan` + `--strict-mcp-config` (no Bash/Write/Edit; reads `diff.patch`) | 1–4 | 600s (`xhigh`: 900s) | Streams `stream-json --verbose` for real `model`, `usage`, and `timeout_partial`; supports `--resume` |
| `opencode` | Official | `--pure --agent plan`; denies `edit`/`write`/`bash`/`webfetch`/`websearch`/`task` and local MCPs; restricts `external_directory` to job dir | 1–4 | 600s (+180s tool-free salvage on 0-byte timeout/exit) | Multi-provider router; runs `opencode models <provider> --verbose` to pass plugin-registered model metadata into `--pure` and clamp supported `variants` |
| `agy` | Official | `--mode plan --disable-slash-commands --settings <path>` denying writes, web, subagents, workflows, and `mcp(*)`; read-only command regex allowlist | 1–4 | 600s (`xhigh`: 900s) | Parses `-<effort>` and `(<effort>)` model suffixes; omits `--effort` when model encodes effort |
| `grok` | Official | `--permission-mode plan --disable-web-search --no-subagents --no-memory --disallowed-tools ...` | 1–4 | 600s (`xhigh`: 900s) | Supports `--reasoning-effort` and `-r <session_id>` |
| `kimi` | Official (**Slow reviewer**) | Cold review injects `--agent-file` (`trust-but-verify-reviewer`) disabling write/shell/web/subagent tools; `-S` Follow-up omits `--agent-file` (Kimi CLI forbids combining them) and inherits the session profile | **1–2** | 600s | Lacks `--no-mcp` (global MCPs can slow turns) and CLI effort flag; effort requests log `local config (<depth> ignored)`; use a fresh Cold review with `Targeted Follow-Up Brief` if strict profile re-assertion is required |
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

## 3. Optional User Config (`~/.config/trust-but-verify/config.json`)

Optional (also checks `$XDG_CONFIG_HOME/trust-but-verify/config.json`); omit for zero-config operation. Keep API keys and secrets out of this file. `reviewers.<cli>` accepts `model`, `effort`, `lens_budget`, `timeout_sec`, and (for `codex`) `allow_nested_sandbox_fallback` (bool, default `false`). Supported keys:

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
- **`opencode` attachment isolation and salvage**: Brief and `diff.patch` are staged inside `work_dir/oc-<job_id>/` and passed via `-f`, denying `external_directory` globally except for that job folder. On round-1 timeout or zero-byte exit after tool steps, a 180s tool-free salvage round runs on the same session.
- **Follow-up**: All 7 Reviewers accept `resume_session` + `followup_text`. When a prior round produced no `session_id`, dispatch a fresh Cold review with `Targeted Follow-Up Brief` from [report-format.md](report-format.md).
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

Optional job fields: `model` (string), `effort` (string), `depth` (`light` | `standard` | `deep`), `timeout_sec` (1–3600 int), `resume_session` + `followup_text` (replaces `brief_path` on Follow-up), `allow_nested_sandbox_fallback` (bool, default `false`). Each result returns `model`, `model_source`, `effort`, `effort_source`, `missing_lenses`, `salvage`, and top-level `workdir_retained_reason`.
