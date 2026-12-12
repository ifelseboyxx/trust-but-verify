"""OpenCode read-only adapter with generic --verbose plugin model passthrough and salvage."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import parsers
import process_exec as pexec
import registry
import session_store
import stream_filters

OPENCODE_BASE_CFG: dict[str, Any] = {
    "agent": {"plan": {"steps": 15}},
    "permission": {
        "edit": "deny",
        "write": "deny",
        "bash": "deny",
        "webfetch": "deny",
        "websearch": "deny",
        "task": "deny",
        "read": {
            "*": "allow",
            "*.png": "deny",
            "*.jpg": "deny",
            "*.jpeg": "deny",
            "*.gif": "deny",
            "*.webp": "deny",
            "*.pdf": "deny",
        },
    },
}

OPENCODE_SALVAGE_CFG: dict[str, Any] = {
    "agent": {"plan": {"steps": 2}},
    "permission": {"*": "deny"},
}


def read_opencode_config(config_path: Path | None = None) -> dict[str, Any]:
    path = config_path if config_path is not None else (Path.home() / ".config" / "opencode" / "opencode.json")
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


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
        if not header or "/" not in header or header.startswith("{"):
            continue
        brace = stdout.find("{", pos)
        if brace == -1:
            break
        # Ensure the JSON object immediately follows this header (no skipped model header).
        between = stdout[pos:brace].strip()
        if between:
            continue
        try:
            obj, end = decoder.raw_decode(stdout, brace)
        except ValueError:
            pos = brace + 1
            continue
        if isinstance(obj, dict):
            models[header] = obj
        pos = end
    return models


def discover_opencode_models_verbose(binary: str, provider: str = "") -> dict[str, dict[str, Any]]:
    """Run read-only `opencode models [provider] --verbose` with strict timeout and byte bounds."""
    cmd = [binary, "models"]
    if provider:
        cmd.append(provider)
    cmd.append("--verbose")
    rc, stdout, _err, timed_out = pexec.run_bounded_probe(
        cmd,
        timeout_sec=15.0,
        env=pexec.build_child_env(target_cli="opencode"),
        max_bytes=4 * 1024 * 1024,
    )
    if not timed_out and rc == 0 and stdout:
        return parse_opencode_models_verbose(stdout)
    return {}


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
    model: str,
    binary: str,
    *,
    local_cfg: dict[str, Any] | None = None,
    verbose_models: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Return (provider_config_patch_for_pure_mode, supported_variants) for any provider/model."""
    if not model or "/" not in model:
        return {}, []
    provider, _, model_id = model.partition("/")
    if not provider or not model_id:
        return {}, []

    cfg = local_cfg if local_cfg is not None else read_opencode_config()
    providers = cfg.get("provider") if isinstance(cfg.get("provider"), dict) else {}
    prov_obj = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
    static_models = prov_obj.get("models") if isinstance(prov_obj.get("models"), dict) else {}
    if model_id in static_models and isinstance(static_models[model_id], dict):
        variants_raw = static_models[model_id].get("variants")
        variants = list(variants_raw.keys()) if isinstance(variants_raw, dict) else []
        return {}, variants

    discovered = verbose_models if verbose_models is not None else discover_opencode_models_verbose(binary, provider)
    meta = discovered.get(model)
    if not isinstance(meta, dict):
        return {}, []
    entry = _extract_provider_entry(meta)
    variants_raw = entry.get("variants")
    variants = list(variants_raw.keys()) if isinstance(variants_raw, dict) else []
    patch = {"provider": {provider: {"models": {model_id: entry}}}}
    return patch, variants


def build_opencode_config_json(
    *,
    provider_patch: dict[str, Any] | None = None,
    allow_external_dirs: tuple[Path, ...] = (),
    salvage: bool = False,
    local_cfg: dict[str, Any] | None = None,
) -> str:
    cfg = json.loads(json.dumps(OPENCODE_SALVAGE_CFG if salvage else OPENCODE_BASE_CFG))
    if not salvage:
        user_oc = local_cfg if local_cfg is not None else read_opencode_config()
        mcp_cfg = user_oc.get("mcp")
        if isinstance(mcp_cfg, dict) and mcp_cfg:
            cfg["mcp"] = {name: {"enabled": False} for name in mcp_cfg}
        ext_perm: dict[str, str] = {"*": "deny"}
        for d in allow_external_dirs:
            ext_perm[f"{d.resolve()}/*"] = "allow"
        cfg.setdefault("permission", {})["external_directory"] = ext_perm
    if provider_patch:
        cfg.update(provider_patch)
    return json.dumps(cfg, ensure_ascii=False, separators=(",", ":"))


def _prepare_opencode_attachments(req: Any) -> tuple[list[Path], tuple[Path, ...]]:
    """Stage job-scoped attachments inside work_dir/oc-<job_id>/ so external_directory stays narrow."""
    oc_dir = req.work_dir / f"oc-{req.job_id}"
    if oc_dir.is_symlink():
        raise ValueError(f"refusing to write through symlink directory: {oc_dir}")
    oc_dir.mkdir(parents=True, exist_ok=True)
    attached: list[Path] = []
    if req.brief_path:
        text = req.brief_path.read_text(encoding="utf-8", errors="replace")
        for prefix in {str(req.work_dir), str(req.work_dir.resolve())}:
            text = text.replace(f"{prefix}/diff.patch", "attached diff.patch")
            text = text.replace(prefix, "attachment directory")
        brief_oc = oc_dir / "brief-oc.md"
        session_store.write_safe_text(brief_oc, text, root_dir=oc_dir)
        attached.append(brief_oc)
    if req.diff_path and req.diff_path.is_file():
        diff_oc = oc_dir / "diff.patch"
        session_store.write_safe_bytes(diff_oc, req.diff_path.read_bytes(), root_dir=oc_dir)
        attached.append(diff_oc)
    return attached, (oc_dir,) if attached else ()


def run_opencode(
    req: Any,
    binary: str,
    timeout_sec: int,
    *,
    resolved_model: str,
    resolved_effort: str,
    local_model: str = "",
    rev_cfg: dict[str, Any] | None = None,
    local_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del rev_cfg
    oc_local_cfg = local_cfg if local_cfg is not None else read_opencode_config()
    oc_local_model = local_model or (
        str(oc_local_cfg.get("model") or "") if isinstance(oc_local_cfg.get("model"), str) else ""
    )
    effective_model = resolved_model or oc_local_model
    provider_patch, supported_variants = resolve_opencode_model_meta(effective_model, binary, local_cfg=oc_local_cfg)

    effort = resolved_effort
    notes: list[str] = []
    if effort and supported_variants:
        effort, clamp_note = registry.clamp_effort(effort, supported_variants)
        if clamp_note:
            notes.append(clamp_note)

    stream_path = req.work_dir / f"opencode-stream-{req.job_id}.jsonl"
    title = req.title or f"trust-but-verify: {req.job_id}"
    attached, allow_dirs = ([], ()) if req.resume_session else _prepare_opencode_attachments(req)
    oc_cfg = build_opencode_config_json(
        provider_patch=provider_patch, allow_external_dirs=allow_dirs, local_cfg=oc_local_cfg
    )
    oc_env = pexec.build_child_env({"OPENCODE_CONFIG_CONTENT": oc_cfg}, target_cli="opencode")

    cmd = [
        binary,
        "run",
        "--pure",
        "--dir",
        str(req.repo_root),
        "--agent",
        "plan",
        "--format",
        "json",
        "--title",
        title,
    ]
    if resolved_model:
        cmd += ["-m", resolved_model]
    if effort:
        cmd += ["--variant", effort]

    if req.resume_session:
        cmd += ["-s", req.resume_session, "--", req.followup_text]
    else:
        for att in attached:
            cmd += ["-f", str(att)]
        cmd += [
            "--",
            (
                "Follow the attached read-only review Brief. Read any attached patch first. "
                "Read only the attached files and repository source, make zero modifications, "
                "and follow the Output language specified in the Brief."
            ),
        ]

    stream_trunc: list[bool] = []
    rc, stderr, timed_out = pexec.run_stream_jsonl(
        cmd,
        cwd=req.repo_root,
        env=oc_env,
        out_jsonl=stream_path,
        timeout_sec=timeout_sec,
        transform=stream_filters.strip_opencode_line,
        truncated_out=stream_trunc,
        root_dir=req.work_dir,
    )
    parsed = parsers.parse_opencode_stream(rc, timed_out, stream_path)
    if stream_trunc:
        parsed["anomalies"].append("opencode stream exceeded byte budget and was truncated")
    needs_salvage = bool(
        parsed.get("session_id")
        and not parsed.get("report")
        and (parsed["status"] == "timeout" or (rc == 0 and int(parsed.get("steps") or 0) > 0))
    )
    if needs_salvage:
        trigger = "timeout" if parsed["status"] == "timeout" else "empty_exit"
        _salvage_opencode(req, binary, resolved_model, effort, title, parsed, provider_patch, trigger=trigger)

    pexec.append_stderr_anomaly(parsed, stderr)
    parsed["version"] = pexec.get_cli_version(binary)
    parsed["local_model"] = oc_local_model
    parsed["local_effort"] = ""
    parsed["effective_effort"] = effort
    parsed["notes"] = notes
    parsed["exit_code"] = rc
    return parsed


def _salvage_opencode(
    req: Any,
    binary: str,
    model_flag: str,
    effort: str,
    title: str,
    parsed: dict[str, Any],
    provider_patch: dict[str, Any],
    *,
    trigger: str = "timeout",
) -> None:
    salvage_path = req.work_dir / f"opencode-salvage-{req.job_id}.jsonl"
    salvage_cfg = build_opencode_config_json(provider_patch=provider_patch, salvage=True)
    salvage_env = pexec.build_child_env({"OPENCODE_CONFIG_CONTENT": salvage_cfg}, target_cli="opencode")
    cmd = [
        binary,
        "run",
        "--pure",
        "--dir",
        str(req.repo_root),
        "--agent",
        "plan",
        "--format",
        "json",
        "--title",
        title,
        "-s",
        parsed["session_id"],
    ]
    if model_flag:
        cmd += ["-m", model_flag]
    if effort:
        cmd += ["--variant", effort]
    prompt = (
        "Time limit reached and all tools are now disabled. Output the structured review report directly "
        "from the evidence already gathered, following the Output language in the Brief and marking uncovered lenses."
        if trigger == "timeout"
        else "Previous round exited with empty report text and all tools are now disabled. Output the structured "
        "review report directly from the evidence already gathered, following the Output language in the Brief."
    )
    cmd += ["--", prompt]
    started = time.monotonic()
    s_trunc: list[bool] = []
    s_rc, s_err, s_to = pexec.run_stream_jsonl(
        cmd,
        cwd=req.repo_root,
        env=salvage_env,
        out_jsonl=salvage_path,
        timeout_sec=registry.OPENCODE_SALVAGE_TIMEOUT_SEC,
        transform=stream_filters.strip_opencode_line,
        truncated_out=s_trunc,
        root_dir=req.work_dir,
    )
    dur = round(time.monotonic() - started, 1)
    salvaged = parsers.parse_opencode_stream(s_rc, s_to, salvage_path)
    if s_trunc:
        salvaged["anomalies"].append("opencode salvage stream exceeded byte budget and was truncated")
    pexec.append_stderr_anomaly(salvaged, s_err)
    s_anomalies = list(salvaged.get("anomalies", []))
    parsed["salvage"] = {
        "trigger": trigger,
        "status": salvaged["status"],
        "duration_sec": dur,
        "steps": salvaged.get("steps"),
        "usage": salvaged.get("usage", {}),
        "exit_code": s_rc,
        "anomalies": s_anomalies,
    }
    if salvaged["report"]:
        r1_usage = parsed.get("usage") if isinstance(parsed.get("usage"), dict) else {}
        r2_usage = salvaged.get("usage") if isinstance(salvaged.get("usage"), dict) else {}
        if trigger == "timeout":
            parsed["status"] = "timeout_partial"
            note = f"opencode round 1 timed out with 0 text bytes; tool-free salvage produced partial report in {dur}s"
        else:
            parsed["status"] = (
                "success"
                if salvaged["status"] == "success"
                else ("timeout_partial" if salvaged["status"] == "timeout_partial" else "failed")
            )
            note = f"opencode round 1 exited with 0 text bytes; tool-free salvage produced report in {dur}s"
        parsed["report"] = salvaged["report"]
        parsed["steps"] = int(parsed.get("steps") or 0) + int(salvaged.get("steps") or 0)
        parsed["usage"] = {
            "scope": "round1+salvage",
            "input_tokens": int(r1_usage.get("input_tokens") or 0) + int(r2_usage.get("input_tokens") or 0),
            "output_tokens": int(r1_usage.get("output_tokens") or 0) + int(r2_usage.get("output_tokens") or 0),
            "reasoning_tokens": int(r1_usage.get("reasoning_tokens") or 0) + int(r2_usage.get("reasoning_tokens") or 0),
            "cost": round(float(r1_usage.get("cost") or 0.0) + float(r2_usage.get("cost") or 0.0), 6),
        }
        parsed["anomalies"].append(note)
    else:
        parsed["anomalies"].append(f"opencode tool-free salvage ({dur}s) produced no report text")
