"""CLI registry, binary resolution, effort clamping, and read-only local probes."""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import models
import user_config

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None  # type: ignore[assignment]

DEFAULT_TIMEOUT_SEC = 900
SLOW_TIMEOUT_SEC = 1800
EXTENDED_TIMEOUT_SEC = 1500
EXTENDED_LENS_COUNT = 3
SLOW_REVIEWER_MAX_LENSES = 2
NORMAL_MAX_LENSES = 4

DEPTH_TO_EFFORT: dict[str, str] = {"light": "low", "standard": "", "deep": "xhigh"}

AGY_SLUG_EFFORT_RE = re.compile(r"-(low|medium|high|xhigh|max)$", re.IGNORECASE)
AGY_DISPLAY_EFFORT_RE = re.compile(r"\((low|medium|high|xhigh|max)\)$", re.IGNORECASE)

EFFORT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "none": ("none", "low", "medium", "high"),
    "low": ("low", "none", "medium", "high"),
    "medium": ("medium", "high", "low", "max"),
    "high": ("high", "max", "xhigh", "medium", "low"),
    "xhigh": ("xhigh", "max", "high", "medium"),
    "max": ("max", "xhigh", "high", "medium"),
}


@dataclass(frozen=True)
class CliProfile:
    cli: str
    slow_reviewer: bool = False
    experimental: bool = False
    extra_bins: tuple[str, ...] = ()


PROFILES: dict[str, CliProfile] = {
    "codex": CliProfile("codex"),
    "claude": CliProfile("claude", extra_bins=("~/.local/bin/claude",)),
    "opencode": CliProfile("opencode"),
    "agy": CliProfile("agy", extra_bins=("~/.local/bin/agy",)),
    "grok": CliProfile("grok", extra_bins=("~/.grok/bin/grok",)),
    "kimi": CliProfile("kimi", slow_reviewer=True),
    "codebuddy": CliProfile("codebuddy", experimental=True, extra_bins=("~/.local/bin/codebuddy",)),
    "traecli": CliProfile("traecli", experimental=True, extra_bins=("~/.local/bin/traecli",)),
    "mcode": CliProfile("mcode", experimental=True, extra_bins=("~/.minimax-code/bin/mcode",)),
}

CLI_ALIASES: dict[str, str] = {"minimax": "mcode"}

_WS = " \t"  # Real space + tab (no \t escape inside [...]) for POSIX ERE + Python/RE2/JS parity.
_NO_META = rf"[^;&|`$<>{_WS}]"
_AGY_GIT_LONG = (
    r"--(stat|numstat|shortstat|summary|name-only|name-status|patch|no-patch|oneline|cached|staged|porcelain"
    r"|short|branch|untracked-files(=[a-z]+)?|no-ext-diff|no-textconv|no-color|color(=[a-z]+)?|no-pager"
    r"|unified(=[0-9]+)?|word-diff(=[a-z]+)?|ignore-space-change|ignore-all-space|ignore-blank-lines"
    rf"|format(={_NO_META}+)?|pretty(={_NO_META}+)?|abbrev-commit|graph|decorate(=[a-z]+)?|all"
    rf"|first-parent|merges|no-merges|follow|reverse|max-count(=[0-9]+)?|since(={_NO_META}+)?"
    rf"|until(={_NO_META}+)?|after(={_NO_META}+)?|before(={_NO_META}+)?|author(={_NO_META}+)?"
    rf"|grep(={_NO_META}+)?|pickaxe-regex|full-index|raw|verify|quiet|show-toplevel|is-inside-work-tree"
    r"|abbrev-ref|symbolic-full-name|others|exclude-standard|count|tags|always|long|line-porcelain"
    r"|incremental|find-renames(=[0-9%]+)?|find-copies(=[0-9%]+)?|base|ours|theirs|check"
    r"|diff-filter=[A-Za-z*]+|no-index)"
)
_AGY_GIT_ARG = rf"([^;&|`$<>{_WS}-]{_NO_META}*|-[A-Za-z0-9][A-Za-z0-9.,:=_/@-]*|--|{_AGY_GIT_LONG})"
_AGY_GIT_RO = (
    rf"git([{_WS}]+-C[{_WS}]+{_NO_META}+)?[{_WS}]+"
    r"((status|diff|log|show|rev-parse|rev-list|blame|ls-files|merge-base|"
    rf"shortlog|describe|cat-file)([{_WS}]+{_AGY_GIT_ARG})*|"
    rf"branch([{_WS}]+(--show-current|--list|-l|-a|--all|-r|--remotes|-v|-vv))*|"
    rf"tag([{_WS}]+(--list|-l))*)"
)
_AGY_RG_LONG = (
    r"--(line-number|no-line-number|with-filename|no-filename|heading|no-heading|ignore-case|smart-case"
    r"|case-sensitive|fixed-strings|word-regexp|invert-match|files-with-matches|files-without-match|files"
    r"|count|count-matches|glob|iglob|type|type-not|type-list|hidden|no-ignore|follow|multiline"
    r"|multiline-dotall|only-matching|quiet|max-count|max-depth|context|before-context|after-context"
    rf"|regexp|color|json|vimgrep|stats|sort|sortr|trim|pcre2)(={_NO_META}+)?"
)
_AGY_RG_ARG = rf"([^;&|`$<>{_WS}-]{_NO_META}*|-[A-Za-z0-9]+(={_NO_META}+)?|--|{_AGY_RG_LONG})"
_AGY_CMD_ATOM = (
    rf"(rtk[{_WS}]+)?("
    + _AGY_GIT_RO
    + rf"|rg([{_WS}]+{_AGY_RG_ARG})*"
    + rf"|(gh[{_WS}]+pr[{_WS}]+(list|view|diff|checks)|"
    rf"grep|ls|wc|head|tail|cat|nl|stat|file|shasum|cut|tr|pwd)([{_WS}][^;&|`$<>]*)?)"
)
AGY_READONLY_CMD_REGEX = rf"^{_AGY_CMD_ATOM}([{_WS}]*(\||&&)[{_WS}]*{_AGY_CMD_ATOM})*$"

KIMI_AGENT_MD = """---
name: trust-but-verify-reviewer
description: Strictly read-only code reviewer with write, shell, media, web, and subagent tools disabled.
disallowedTools:
  - Write
  - Edit
  - Bash
  - ReadMediaFile
  - FetchURL
  - WebFetch
  - WebSearch
  - Agent
  - Task
  - WriteFile
  - StrReplaceFile
---
Strictly read-only review mode: inspect source text only as
needed, keep the repository untouched, and follow the Output language specified in the Brief.
"""

MCODE_APPEND_SYSTEM_PROMPT = (
    "Strictly read-only review mode: inspect source text and "
    "read-only commands only, skip images/PDFs/network/MCP/subagents, keep the repository untouched, "
    "and follow the Output language specified in the Brief."
)


def canonical_cli(name: str, cfg: dict[str, Any] | None = None) -> str:
    low = name.strip().lower()
    if cfg:
        mapped_cli, _ = user_config.resolve_user_alias(low, cfg)
        low = mapped_cli
    return CLI_ALIASES.get(low, low)


def resolve_cli_and_model(
    name: str, explicit_model: str = "", cfg: dict[str, Any] | None = None
) -> tuple[str, str, str]:
    """Resolve CLI name and effective model -> (cli, model, source)."""
    alias_cli, alias_model = user_config.resolve_user_alias(name, cfg or {})
    cli = CLI_ALIASES.get(alias_cli, alias_cli)
    if explicit_model.strip():
        return cli, explicit_model.strip(), "explicit"
    if alias_model:
        return cli, alias_model, "user config"
    rev_cfg = ((cfg or {}).get("reviewers") or {}).get(cli) or {}
    cfg_model = str(rev_cfg.get("model") or "").strip()
    if cfg_model:
        return cli, cfg_model, "user config"
    return cli, "", ""


def resolve_effort(
    cli: str,
    explicit_effort: str = "",
    depth: str = "",
    cfg: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Resolve requested effort -> (effort, source) without inventing defaults."""
    if explicit_effort.strip():
        return explicit_effort.strip().lower(), "explicit"
    if mapped := DEPTH_TO_EFFORT.get(depth.strip().lower()):
        return mapped, "explicit"
    rev_cfg = ((cfg or {}).get("reviewers") or {}).get(cli) or {}
    cfg_effort = str(rev_cfg.get("effort") or "").strip().lower()
    if cfg_effort:
        return cfg_effort, "user config"
    return "", ""


def extract_agy_effort_suffix(model: str) -> str:
    trimmed = model.strip()
    for pat in (AGY_SLUG_EFFORT_RE, AGY_DISPLAY_EFFORT_RE):
        if match := pat.search(trimmed):
            return match.group(1).lower()
    return ""


def clamp_effort(requested: str, supported: list[str] | tuple[str, ...]) -> tuple[str, str]:
    """Clamp requested effort to the nearest supported option when a list is declared."""
    if not requested or not supported:
        return requested, ""
    lower_map = {opt.lower(): opt for opt in supported if isinstance(opt, str) and opt.strip()}
    if not lower_map:
        return requested, ""
    req_low = requested.lower()
    if req_low in lower_map:
        return lower_map[req_low], ""
    for cand in EFFORT_FALLBACKS.get(req_low, ()):
        if cand in lower_map:
            chosen = lower_map[cand]
            return chosen, f"effort clamped ({requested}->{chosen})"
    first = next(iter(lower_map.values()))
    return first, f"effort clamped ({requested}->{first})"


def resolve_binary(cli: str, cfg: dict[str, Any] | None = None) -> str | None:
    """Resolve binary for a canonical CLI name (built-in aliases only; never double-expands user aliases)."""
    del cfg
    low = cli.strip().lower()
    name = CLI_ALIASES.get(low, low)
    profile = PROFILES.get(name)
    if profile is None:
        return None
    safe_dirs = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and os.path.isabs(p)]
    found = shutil.which(profile.cli, path=os.pathsep.join(safe_dirs)) if safe_dirs else None
    if found:
        return str(Path(found).resolve())
    for raw in profile.extra_bins:
        candidate = Path(os.path.expanduser(raw)).resolve()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def is_slow_reviewer(cli: str, model: str = "", cfg: dict[str, Any] | None = None) -> bool:
    name = canonical_cli(cli, cfg)
    if (profile := PROFILES.get(name)) and profile.slow_reviewer:
        return True
    rev_cfg = ((cfg or {}).get("reviewers") or {}).get(name) or {}
    if isinstance(rev_cfg.get("lens_budget"), int) and rev_cfg["lens_budget"] <= SLOW_REVIEWER_MAX_LENSES:
        return True
    return user_config.matches_slow_pattern(model, cfg or {})


def lens_budget_for(cli: str, model: str = "", cfg: dict[str, Any] | None = None, *, whole_repo: bool = False) -> int:
    name = canonical_cli(cli, cfg)
    if whole_repo and name == "traecli":
        return 1
    cap = SLOW_REVIEWER_MAX_LENSES if is_slow_reviewer(name, model, cfg) else NORMAL_MAX_LENSES
    rev_cfg = ((cfg or {}).get("reviewers") or {}).get(name) or {}
    budget = rev_cfg.get("lens_budget")
    return min(budget, cap) if isinstance(budget, int) else cap


def resolve_timeout(
    cli: str, model: str, lens_count: int, cfg: dict[str, Any], explicit: int | None, *, whole_repo: bool = False
) -> tuple[int, str]:
    if explicit is not None:
        return explicit, "explicit"
    name = canonical_cli(cli, cfg)
    if (configured := cfg.get("reviewers", {}).get(name, {}).get("timeout_sec")) is not None:
        return configured, "user config"
    if is_slow_reviewer(name, model, cfg):
        return SLOW_TIMEOUT_SEC, "slow_reviewer"
    if whole_repo and name == "traecli":
        return EXTENDED_TIMEOUT_SEC, "whole_repo"
    if name in ("grok", "opencode"):
        return EXTENDED_TIMEOUT_SEC, "cli_default"
    if lens_count >= EXTENDED_LENS_COUNT:
        return EXTENDED_TIMEOUT_SEC, "lens_count"
    return DEFAULT_TIMEOUT_SEC, "default"


def _load_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8", errors="replace")
    if tomllib is not None:
        try:
            data = tomllib.loads(raw)
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}
    return _fallback_toml_kv(raw)


def _split_toml_path(header: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    in_quote = ""
    for ch in header:
        if in_quote:
            if ch == in_quote:
                in_quote = ""
            else:
                buf.append(ch)
        elif ch in ('"', "'"):
            in_quote = ch
        elif ch == ".":
            if tok := "".join(buf).strip():
                parts.append(tok)
            buf = []
        else:
            buf.append(ch)
    if tok := "".join(buf).strip():
        parts.append(tok)
    return parts


def _strip_toml_comment(line: str) -> str:
    in_quote = ""
    escaped = False
    for idx, ch in enumerate(line):
        if in_quote:
            if escaped:
                escaped = False
            elif in_quote == '"' and ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = ""
        elif ch in ('"', "'"):
            in_quote = ch
        elif ch == "#":
            return line[:idx].strip()
    return line.strip()


def _descend_toml(root: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    curr = root
    for key in keys:
        if not isinstance(curr.get(key), dict):
            curr[key] = {}
        curr = curr[key]
    return curr


def _fallback_toml_kv(text: str) -> dict[str, Any]:
    """Minimal fallback parser for top-level and dotted/quoted [section] tables."""
    data: dict[str, Any] = {}
    section: dict[str, Any] = data
    for raw_line in text.splitlines():
        line = _strip_toml_comment(raw_line)
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = _descend_toml(data, _split_toml_path(line[1:-1].strip()))
            continue
        if "=" not in line:
            continue
        raw_key, _, value = line.partition("=")
        keys = _split_toml_path(raw_key.strip())
        if keys:
            val = value.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            _descend_toml(section, keys[:-1])[keys[-1]] = val
    return data


def _read_minimax_models_yaml(path: Path) -> dict[str, Any]:
    """Parse non-secret defaultModel and effortOptions from ~/.minimax/config.yaml."""
    if not path.is_file():
        return {"default_model": "", "models": {}}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    default_model = ""
    models: dict[str, dict[str, Any]] = {}
    in_models, models_indent = False, -1
    current_model, model_indent = "", -1
    in_effort, effort_indent = False, -1

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0 and stripped.startswith("defaultModel:"):
            default_model = stripped.partition(":")[2].strip().strip('"').strip("'")
            in_models = False
            continue
        if stripped == "models:":
            in_models, models_indent, current_model, in_effort = True, indent, "", False
            continue
        if not in_models:
            continue
        if indent <= models_indent:
            in_models, current_model, in_effort = False, "", False
            continue
        if current_model and indent <= model_indent:
            current_model, in_effort = "", False
        if not current_model and stripped.endswith(":"):
            current_model = stripped[:-1].strip().strip('"').strip("'")
            model_indent = indent
            models[current_model] = {"effort_options": []}
            in_effort = False
            continue
        if not current_model:
            continue
        if stripped.startswith("effortOptions:"):
            rhs = stripped.partition(":")[2].strip()
            if rhs.startswith("[") and rhs.endswith("]"):
                items = [x.strip().strip('"').strip("'") for x in rhs[1:-1].split(",") if x.strip()]
                models[current_model]["effort_options"] = items
                in_effort = False
            else:
                in_effort, effort_indent = True, indent
            continue
        if in_effort:
            if indent > effort_indent and stripped.startswith("- "):
                models[current_model]["effort_options"].append(stripped[2:].strip().strip('"').strip("'"))
            else:
                in_effort = False
    return {"default_model": default_model, "models": models}


def mcode_effort_options(model_id: str, yaml_path: Path | None = None) -> list[str] | None:
    """Return declared effortOptions for model_id, [] if declared without options, or None if unknown."""
    path = yaml_path if yaml_path is not None else (Path.home() / ".minimax" / "config.yaml")
    info = _read_minimax_models_yaml(path)
    models = info.get("models") or {}
    target = model_id or str(info.get("default_model") or "")
    if not target:
        return None
    bare = target.split("/", 1)[-1] if "/" in target else target
    for key in (bare, target):
        if key in models:
            return list(models[key].get("effort_options") or [])
    return None


def _read_json_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def probe_local_cli(cli: str, *, offline: bool = False, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read-only probe of binary path and non-secret local defaults for one CLI."""
    name = canonical_cli(cli, cfg)
    if name not in PROFILES:
        raise ValueError(f"unsupported reviewer CLI: {cli}")
    binary = resolve_binary(name, cfg)
    profile = PROFILES[name]
    rev_cfg = ((cfg or {}).get("reviewers") or {}).get(name) or {}

    local_model, local_effort = "", ""
    available_models: list[str] = []

    if name in ("codex", "traecli"):
        path = Path.home() / ".codex" / "config.toml"
        if name == "traecli":
            path = Path(os.environ.get("TRAE_HOME") or "~/.trae").expanduser() / "traecli.toml"
        data = _load_toml(path)
        local_model = str(data.get("model") or "")
        local_effort = str(data.get("model_reasoning_effort") or "")
    elif name in ("claude", "codebuddy"):
        config_dir = Path.home() / f".{name}"
        if name == "codebuddy" and (custom_dir := os.environ.get("CODEBUDDY_CONFIG_DIR")):
            config_dir = Path(custom_dir).expanduser()
        data = _read_json_file(config_dir / "settings.json")
        local_model = str(data.get("model") or "") if isinstance(data.get("model"), str) else ""
        raw_eff = data.get("reasoningEffort") if name == "codebuddy" else data.get("effortLevel") or data.get("effort")
        local_effort = str(raw_eff) if isinstance(raw_eff, str) else ""
    elif name == "kimi":
        data = _load_toml(Path.home() / ".kimi-code" / "config.toml")
        thinking = data.get("thinking") if isinstance(data.get("thinking"), dict) else {}
        models_raw = data.get("models") if isinstance(data.get("models"), dict) else {}
        local_model = str(data.get("default_model") or "")
        local_effort = str(thinking.get("effort") or "")
        available_models = sorted(models_raw.keys())
    elif name == "agy":
        data = _read_json_file(Path.home() / ".gemini" / "antigravity-cli" / "settings.json")
        local_model = str(data.get("model") or "") if isinstance(data.get("model"), str) else ""
        local_effort = extract_agy_effort_suffix(local_model)
    elif name == "mcode":
        info = _read_minimax_models_yaml(Path.home() / ".minimax" / "config.yaml")
        local_model = str(info.get("default_model") or "")
        available_models = sorted((info.get("models") or {}).keys())
    elif name == "grok":
        data = _load_toml(Path.home() / ".grok" / "config.toml")
        models_sec = data.get("models") if isinstance(data.get("models"), dict) else {}
        local_model = str(models_sec.get("default") or "")
        local_effort = str(models_sec.get("default_reasoning_effort") or "")
        cache = _read_json_file(Path.home() / ".grok" / "models_cache.json")
        if isinstance(cache.get("models"), dict):
            available_models = sorted(cache["models"].keys())
    elif name == "opencode":
        data = _read_json_file(Path.home() / ".config" / "opencode" / "opencode.json")
        local_model = str(data.get("model") or "") if isinstance(data.get("model"), str) else ""
        available_models = models.inventory(binary, data, offline=offline)
        small_model = data.get("small_model")

    effective_model = str(rev_cfg.get("model") or local_model)
    result: dict[str, Any] = {
        "cli": name,
        "installed": binary is not None,
        "binary": binary,
        "experimental": profile.experimental,
        "slow_reviewer": is_slow_reviewer(name, effective_model, cfg),
        "lens_budget": lens_budget_for(name, effective_model, cfg),
        "local_config_model": local_model,
        "local_config_effort": local_effort,
    }
    if rev_cfg:
        result["user_config"] = dict(rev_cfg)
    if available_models:
        result["available_models"] = available_models
    if name == "opencode":
        if isinstance(small_model, str) and small_model.strip():
            result["local_small_model"] = small_model.strip()
        if offline:
            result["offline"] = True
    return result
