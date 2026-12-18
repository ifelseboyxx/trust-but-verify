"""Optional user-local configuration loader for trust-but-verify (pure stdlib)."""

from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path
from typing import Any

MAX_TIMEOUT_SEC = 7200
MAX_CONFIG_BYTES = 128 * 1024
VALID_EFFORTS: frozenset[str] = frozenset({"none", "low", "medium", "high", "xhigh", "max"})
ALLOWED_TOP_KEYS: frozenset[str] = frozenset(
    {
        "reviewers",
        "aliases",
        "slow_model_patterns",
        "host_preferred_reviewer",
        "default_output_language",
    }
)
ALLOWED_REVIEWER_KEYS: frozenset[str] = frozenset(
    {"model", "effort", "lens_budget", "timeout_sec", "allow_nested_sandbox_fallback"}
)
RESERVED_CLI_NAMES: frozenset[str] = frozenset(
    {"codex", "claude", "codebuddy", "opencode", "agy", "grok", "kimi", "traecli", "mcode", "minimax"}
)


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "trust-but-verify" / "config.json"


def _empty_config(path: Path) -> dict[str, Any]:
    return {
        "path": str(path),
        "loaded": False,
        "error": "",
        "reviewers": {},
        "aliases": {},
        "slow_model_patterns": [],
        "host_preferred_reviewer": {},
        "default_output_language": "",
    }


def _validate_reviewer_entry(name: str, entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise TypeError(f"reviewers.{name} must be an object")
    unknown = set(entry) - ALLOWED_REVIEWER_KEYS
    if unknown:
        raise ValueError(f"reviewers.{name} has unknown keys: {', '.join(sorted(unknown))}")
    cleaned: dict[str, Any] = {}
    if "model" in entry and entry["model"] is not None:
        if not isinstance(entry["model"], str) or not entry["model"].strip():
            raise ValueError(f"reviewers.{name}.model must be a non-empty string")
        cleaned["model"] = entry["model"].strip()
    if "effort" in entry and entry["effort"] is not None:
        if not isinstance(entry["effort"], str) or entry["effort"].strip().lower() not in VALID_EFFORTS:
            raise ValueError(f"reviewers.{name}.effort must be one of {sorted(VALID_EFFORTS)}")
        cleaned["effort"] = entry["effort"].strip().lower()
    if "lens_budget" in entry and entry["lens_budget"] is not None:
        val = entry["lens_budget"]
        if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 8):
            raise ValueError(f"reviewers.{name}.lens_budget must be an integer between 1 and 8")
        cleaned["lens_budget"] = val
    if "timeout_sec" in entry and entry["timeout_sec"] is not None:
        val = entry["timeout_sec"]
        if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= MAX_TIMEOUT_SEC):
            raise ValueError(f"reviewers.{name}.timeout_sec must be an integer between 1 and {MAX_TIMEOUT_SEC}")
        cleaned["timeout_sec"] = val
    if "allow_nested_sandbox_fallback" in entry and entry["allow_nested_sandbox_fallback"] is not None:
        val = entry["allow_nested_sandbox_fallback"]
        if not isinstance(val, bool):
            raise ValueError(f"reviewers.{name}.allow_nested_sandbox_fallback must be a boolean")
        cleaned["allow_nested_sandbox_fallback"] = val
    return cleaned


def load_user_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load optional user config atomically; invalid files leave zero partial state."""
    path = config_path if config_path is not None else default_config_path()
    if not path.is_file():
        return _empty_config(path)
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            err_cfg = _empty_config(path)
            err_cfg["error"] = f"user config exceeds {MAX_CONFIG_BYTES} bytes: {path}"
            return err_cfg
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise TypeError("top-level JSON value must be an object")
        unknown_top = set(raw) - ALLOWED_TOP_KEYS
        if unknown_top:
            raise ValueError(f"unknown top-level keys: {', '.join(sorted(unknown_top))}")

        reviewers: dict[str, dict[str, Any]] = {}
        reviewers_raw = raw.get("reviewers")
        if reviewers_raw is not None:
            if not isinstance(reviewers_raw, dict):
                raise ValueError("reviewers must be an object")
            for k, v in reviewers_raw.items():
                if not isinstance(k, str) or not k.strip():
                    raise ValueError("reviewer keys must be non-empty strings")
                reviewers[k.strip().lower()] = _validate_reviewer_entry(k.strip().lower(), v)

        aliases: dict[str, str] = {}
        aliases_raw = raw.get("aliases")
        if aliases_raw is not None:
            if not isinstance(aliases_raw, dict):
                raise ValueError("aliases must be an object")
            for k, v in aliases_raw.items():
                if not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip():
                    raise ValueError("aliases entries must map non-empty strings to non-empty strings")
                alias_key = k.strip().lower()
                if alias_key in RESERVED_CLI_NAMES:
                    raise ValueError(f"aliases cannot override built-in reviewer name: {alias_key}")
                aliases[alias_key] = v.strip()

        slow_patterns: list[str] = []
        slow_raw = raw.get("slow_model_patterns")
        if slow_raw is not None:
            if not isinstance(slow_raw, list) or not all(isinstance(x, str) and x.strip() for x in slow_raw):
                raise ValueError("slow_model_patterns must be an array of non-empty strings")
            slow_patterns = [x.strip() for x in slow_raw]

        host_pref: dict[str, str] = {}
        pref_raw = raw.get("host_preferred_reviewer")
        if pref_raw is not None:
            if not isinstance(pref_raw, dict):
                raise ValueError("host_preferred_reviewer must be an object")
            for k, v in pref_raw.items():
                if not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip():
                    raise ValueError("host_preferred_reviewer entries must be non-empty strings")
                host_pref[k.strip().lower()] = v.strip().lower()

        default_lang = ""
        lang_raw = raw.get("default_output_language")
        if lang_raw is not None:
            if not isinstance(lang_raw, str) or not lang_raw.strip():
                raise ValueError("default_output_language must be a non-empty string")
            default_lang = lang_raw.strip()

        result = _empty_config(path)
        result["reviewers"] = reviewers
        result["aliases"] = aliases
        result["slow_model_patterns"] = slow_patterns
        result["host_preferred_reviewer"] = host_pref
        result["default_output_language"] = default_lang
        result["loaded"] = True
        return result
    except (OSError, TypeError, ValueError) as err:
        failed = _empty_config(path)
        failed["error"] = f"invalid user config ({path}): {err}"
        return failed


def resolve_user_alias(name: str, cfg: dict[str, Any]) -> tuple[str, str]:
    """Resolve user alias into (cli_name, optional_model_override)."""
    key = name.strip().lower()
    target = (cfg.get("aliases") or {}).get(key, "")
    if not target:
        return key, ""
    if ":" in target:
        cli_part, _, model_part = target.partition(":")
        return cli_part.strip().lower(), model_part.strip()
    return target.strip().lower(), ""


def matches_slow_pattern(model: str, cfg: dict[str, Any]) -> bool:
    if not model:
        return False
    for pattern in cfg.get("slow_model_patterns") or ():
        if fnmatch.fnmatch(model, pattern):
            return True
    return False
