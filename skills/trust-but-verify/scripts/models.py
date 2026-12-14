"""OpenCode provider discovery and model-name matching for a single dispatch."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import process_exec as pexec

MAX_METADATA_BYTES = 4 * 1024 * 1024
DISCOVERY_TIMEOUT_SEC = 15.0
MAX_ERROR_CHARS = 200
PROVIDER = re.compile(r"[^\s/-][^\s/]*")
MODEL_ID = re.compile(PROVIDER.pattern + r"(?:/[^\s/]+)+")
OPENCODE_MODEL = "opencode.model"
OPENCODE_SMALL_MODEL = "opencode.small_model"
DISCOVERY = "discovery"


@dataclass
class Catalog:
    entries: dict[str, dict[str, Any]] = field(default_factory=dict)
    issues: dict[str, str] = field(default_factory=dict)


def candidates(name: str, available_models: list[str]) -> list[str]:
    """Match whole path segments and their hyphenated variants, including nested gateways."""
    query = name.strip().casefold()
    if not query:
        return []
    names = {m for m in available_models if isinstance(m, str) and MODEL_ID.fullmatch(m)}
    return sorted(
        model
        for model in names
        if model.casefold() == query
        or any(segment == query or segment.startswith(query + "-") for segment in model.casefold().split("/"))
    )


def _static_models(local_cfg: dict[str, Any], provider: str) -> dict[str, Any]:
    providers = local_cfg.get("provider")
    info = providers.get(provider) if isinstance(providers, dict) else None
    models = info.get("models") if isinstance(info, dict) else None
    return models if isinstance(models, dict) else {}


def static_names(local_cfg: dict[str, Any]) -> list[str]:
    providers = local_cfg.get("provider")
    if not isinstance(providers, dict):
        return []
    return sorted(
        f"{provider}/{model}"
        for provider in providers
        for model, meta in _static_models(local_cfg, provider).items()
        if isinstance(meta, dict)
    )


def inventory(binary: str | None, local_cfg: dict[str, Any], *, offline: bool) -> list[str]:
    names = set(static_names(local_cfg))
    if binary and not offline:
        rc, stdout, _, timed_out = pexec.run_bounded_probe(
            [binary, "models"],
            timeout_sec=DISCOVERY_TIMEOUT_SEC,
            env=pexec.build_child_env(target_cli="opencode"),
            max_bytes=1024 * 1024,
        )
        if not timed_out and rc == 0:
            names.update(line.strip() for line in stdout.splitlines() if MODEL_ID.fullmatch(line.strip()))
    return sorted(names)


def resolve_name(name: str, info: dict[str, Any]) -> dict[str, Any]:
    # Only a named model family can use the small-model preference. Bare OpenCode keeps its own default.
    preferred = (
        ("user config", info.get("user_config", {}).get("model")),
        (OPENCODE_MODEL, info.get("local_config_model")),
        (OPENCODE_SMALL_MODEL, info.get("local_small_model")),
    )
    names = list(info.get("available_models", []))
    if info.get("offline"):
        names.extend(model for _, model in preferred if model)
    matches = candidates(name, names)
    for source, model in preferred:
        if model in matches:
            return {"status": "resolved", "model": model, "model_source": source}
    if len(matches) == 1:
        return {"status": "resolved", "model": matches[0], "model_source": DISCOVERY}
    return {"status": "ambiguous" if matches else "not_found", "candidates": matches}


def parse_opencode_models_verbose(stdout: str) -> dict[str, dict[str, Any]]:
    """Parse `opencode models [provider] --verbose` into { 'provider/model_id': metadata_dict }."""
    models: dict[str, dict[str, Any]] = {}
    decoder = json.JSONDecoder()
    pos = 0
    length = len(stdout)
    while pos < length:
        nl = stdout.find("\n", pos)
        if nl == -1:
            break
        header = stdout[pos:nl].strip()
        pos = nl + 1
        if not MODEL_ID.fullmatch(header):
            continue
        # Only the next nonblank line can belong to this model.
        while pos < length and stdout[pos].isspace():
            pos += 1
        if pos == length or stdout[pos] != "{":
            continue
        try:
            obj, end = decoder.raw_decode(stdout, pos)
        except (ValueError, RecursionError):
            continue
        if isinstance(obj, dict):
            models[header] = obj
        pos = end
    return models


def catalog(
    binary: str, model_names: list[str], local_cfg: dict[str, Any], *, deadline: float | None = None
) -> Catalog:
    """Keep the snapshot local to one run so worker threads do not race or reuse stale plugins."""
    result = Catalog()
    targets = set(model_names).difference(static_names(local_cfg))
    for provider in sorted({model.split("/", 1)[0] for model in targets if "/" in model}):
        if not PROVIDER.fullmatch(provider):
            result.issues[provider] = "invalid provider name"
            continue
        timeout = DISCOVERY_TIMEOUT_SEC if deadline is None else min(DISCOVERY_TIMEOUT_SEC, deadline - time.monotonic())
        if timeout <= 0:
            result.issues[provider] = "time budget exhausted"
            break
        rc, stdout, stderr, timed_out = pexec.run_bounded_probe(
            [binary, "models", provider, "--verbose"],
            timeout_sec=timeout,
            env=pexec.build_child_env(target_cli="opencode"),
            max_bytes=MAX_METADATA_BYTES,
        )
        if timed_out:
            result.issues[provider] = "timed out"
        elif rc:
            result.issues[provider] = f"exit={rc} {pexec.redact_secrets(stderr).strip()[-MAX_ERROR_CHARS:]}"
        else:
            entries = parse_opencode_models_verbose(stdout)
            matched = {key: val for key, val in entries.items() if key.startswith(provider + "/")}
            if not matched:
                result.issues[provider] = "no metadata returned for provider"
            elif len(stdout.encode("utf-8")) >= MAX_METADATA_BYTES:
                result.issues[provider] = "metadata reached the byte limit"
            result.entries.update(matched)
    return result


def _extract_provider_entry(meta: dict[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = {}
    for key in ("name", "limit", "capabilities", "variants", "options", "headers", "cost"):
        val = meta.get(key)
        if val is not None:
            entry[key] = json.loads(json.dumps(val))
    if "name" not in entry and isinstance(meta.get("id"), str):
        entry["name"] = meta["id"]
    return entry


def resolve_opencode_model_meta(
    model: str, local_cfg: dict[str, Any], catalog: Catalog, anomalies: list[str]
) -> tuple[dict[str, Any], list[str]]:
    """Only inject metadata absent from static config, allowing native models to run without a patch."""
    provider, _, model_id = model.partition("/")
    if not provider or not model_id:
        return {}, []
    static = _static_models(local_cfg, provider).get(model_id)
    if isinstance(static, dict):
        variants = static.get("variants")
        return {}, list(variants) if isinstance(variants, dict) else []

    meta = catalog.entries.get(model)
    issue = catalog.issues.get(provider)
    if issue or meta is None:
        anomalies.append(f"opencode model discovery for {model}: {issue or 'model not listed'}")
    if meta is None:
        return {}, []
    entry = _extract_provider_entry(meta)
    variants = entry.get("variants")
    patch = {"provider": {provider: {"models": {model_id: entry}}}}
    return patch, list(variants) if isinstance(variants, dict) else []
