"""OpenCode read-only adapter with generic --verbose plugin model passthrough and salvage."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import models
import parsers
import process_exec as pexec
import progress
import registry
import session_store
import stream_filters

OPENCODE_SALVAGE_TIMEOUT_SEC = 420
OPENCODE_SALVAGE_STEP_DOWN_EFFORTS: frozenset[str] = frozenset({"xhigh", "max"})
OPENCODE_SALVAGE_EFFORT_ORDER: tuple[str, ...] = ("high", "medium", "low", "none")
OPENCODE_REASONING_SALVAGE_ORDER: tuple[str, ...] = ("medium", "low", "none", "high", "xhigh")
OPENCODE_EFFORT_TIERS: tuple[str, ...] = ("max", "xhigh", "high", "medium", "low", "none")
REASONING_EXHAUSTED_RE = re.compile(
    r"(?:spent on reasoning"
    r"|reasoning[^\n]{0,80}(?:max[_ ]?tokens|output limit|length limit|token limit|exhausted|truncat|cut at its length)"
    r"|(?:cut at its length|max[_ ]?tokens|output limit|empty reply)[^\n]{0,80}reasoning)",
    re.IGNORECASE,
)
NON_RECOVERABLE_ERROR_RE = re.compile(
    r"(?:quota|rate[ _-]?limit|too many requests|insufficient[_ ]?(?:quota|balance|credit)"
    r"|(?:(?:http(?:/[0-9.]+)?|status(?:[_ ]?code)?|error(?:[_ ]?code)?|code)[\s:=/-]{0,6}\b(?:401|402|403|429|2056)\b"
    r"|\((?:401|402|403|429|2056)\))|unauthorized|forbidden|invalid[_ ]api[_ ]key|authentication"
    r"|model\s*not\s*found|context[_ ]length|prompt[^\n]{0,40}too long|maximum context)",
    re.IGNORECASE,
)
OPENCODE_BASE_CFG: dict[str, Any] = {
    "agent": {"plan": {"steps": 24}},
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


def build_opencode_config_json(
    *,
    provider_patch: dict[str, Any] | None = None,
    allow_external_dirs: tuple[Path, ...] = (),
    salvage: bool = False,
    local_cfg: dict[str, Any] | None = None,
) -> str:
    cfg = json.loads(json.dumps(OPENCODE_SALVAGE_CFG if salvage else OPENCODE_BASE_CFG))
    user_oc = local_cfg if local_cfg is not None else read_opencode_config()
    mcp_cfg = user_oc.get("mcp")
    if isinstance(mcp_cfg, dict) and mcp_cfg:
        cfg["mcp"] = {name: {"enabled": False} for name in mcp_cfg}
    if not salvage:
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


def _review_command(
    req: Any, binary: str, title: str, resolved_model: str, effort: str, attached: list[Path]
) -> list[str]:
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
                "and follow the Output language specified in the Brief. Prioritize the requested checks. "
                "Stop exploring in time to write every Lens section. Mark unresolved gaps Uncovered."
            ),
        ]

    return cmd


def _model_startup_failure(parsed: dict[str, Any], stderr: str) -> bool:
    if parsed["status"] != "failed" or parsed["steps"] or parsed["tool_calls"] or parsed["report"]:
        return False
    errors = "\n".join([stderr, *parsed["anomalies"]])
    return bool(re.search(r"\b(?:provider)?model\s*not\s*found(?:error)?\b", parsers.strip_ansi(errors), re.IGNORECASE))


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
    catalog: models.Catalog | None = None,
) -> dict[str, Any]:
    del rev_cfg
    oc_local_cfg = local_cfg if local_cfg is not None else read_opencode_config()
    oc_local_model = local_model or (
        str(oc_local_cfg.get("model") or "") if isinstance(oc_local_cfg.get("model"), str) else ""
    )
    effective_model = resolved_model or oc_local_model
    if catalog is None:
        catalog = models.catalog(binary, [effective_model], oc_local_cfg)
    stream_path = req.work_dir / f"opencode-stream-{req.job_id}.jsonl"
    title = req.title or f"trust-but-verify: {req.job_id}"
    attached, allow_dirs = ([], ()) if req.resume_session else _prepare_opencode_attachments(req)
    anomalies: list[str] = []
    retry = None
    deadline = time.monotonic() + timeout_sec
    remaining = float(timeout_sec)
    while True:
        provider_patch, variants = models.resolve_opencode_model_meta(effective_model, oc_local_cfg, catalog, anomalies)
        effort, clamp_note = resolved_effort, ""
        if effort and variants:
            effort, clamp_note = registry.clamp_effort(effort, variants)
        if clamp_note:
            progress.notify("settings", effort=effort or "CLI default")
        notes = [clamp_note] if clamp_note else []
        oc_cfg = build_opencode_config_json(
            provider_patch=provider_patch, allow_external_dirs=allow_dirs, local_cfg=oc_local_cfg
        )
        stream_trunc: list[bool] = []
        rc, stderr, timed_out = pexec.run_stream_jsonl(
            _review_command(req, binary, title, resolved_model, effort, attached),
            cwd=req.repo_root,
            env=pexec.build_child_env({"OPENCODE_CONFIG_CONTENT": oc_cfg}, target_cli="opencode"),
            phase="retrying" if retry else "running",
            out_jsonl=stream_path,
            timeout_sec=remaining,
            transform=stream_filters.strip_opencode_line,
            truncated_out=stream_trunc,
            root_dir=req.work_dir,
        )
        parsed = parsers.parse_opencode_stream(rc, timed_out, stream_path)
        if stream_trunc:
            parsed["anomalies"].append("opencode stream exceeded byte budget and was truncated")
            break
        if (
            retry
            or not effective_model
            or effective_model in models.static_names(oc_local_cfg)
            or not _model_startup_failure(parsed, stderr)
        ):
            break
        catalog = models.catalog(binary, [effective_model], {}, deadline=deadline)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            anomalies.append("opencode model refresh exhausted the retry time budget")
            break
        retry = {"trigger": "model_not_found", "exit_code": rc, "duration_sec": round(timeout_sec - remaining, 1)}
        anomalies.append(f"opencode model not found: {effective_model}. Refreshed metadata for one startup retry")

    parsed["anomalies"][:0] = anomalies
    if retry:
        parsed["retry"] = retry
    needs_salvage = _recovery_reason(req, parsed, rc)
    if needs_salvage:
        salvage_note = _salvage_opencode(
            req,
            binary,
            resolved_model,
            effort,
            title,
            parsed,
            provider_patch,
            local_cfg=oc_local_cfg,
            trigger=needs_salvage,
            variants=variants,
        )
        if salvage_note:
            notes.append(salvage_note)

    pexec.append_stderr_anomaly(parsed, stderr)
    parsed["version"] = pexec.get_cli_version(binary)
    parsed["local_model"] = oc_local_model
    parsed["local_effort"] = ""
    parsed["effective_effort"] = effort
    parsed["notes"] = notes
    parsed["exit_code"] = rc
    return parsed


def _unfinished(report: str, lenses: list[str]) -> list[str]:
    coverage = parsers.lens_coverage(report, lenses)
    return [lens for lens, state in coverage.items() if state in ("missing", "malformed")]


def _is_reasoning_exhausted(parsed: dict[str, Any]) -> bool:
    errors = parsed.get("stream_errors") or ()
    if not errors:
        return False
    combined = parsers.strip_ansi("\n".join(str(err) for err in errors))
    return bool(REASONING_EXHAUSTED_RE.search(combined) and not NON_RECOVERABLE_ERROR_RE.search(combined))


def _recovery_reason(req: Any, parsed: dict[str, Any], rc: int) -> str:
    if not parsed.get("session_id"):
        return ""
    status = parsed["status"]
    if status == "timeout":
        return "timeout"
    if status != "timeout_partial":
        if not parsed["steps"]:
            return ""
        if rc or parsed.get("stream_error"):
            if not _is_reasoning_exhausted(parsed):
                return ""
            if not parsed["report"]:
                return "reasoning_exhausted"
            if req.resume_session or req.previous_digest or not _unfinished(parsed["report"], req.lenses):
                return ""
            return "reasoning_exhausted"
    if not parsed["report"]:
        return "empty_exit"
    if req.resume_session or req.previous_digest or not _unfinished(parsed["report"], req.lenses):
        return ""
    if status == "timeout_partial":
        return "timeout_partial"
    return "step_limit" if parsed["steps"] >= OPENCODE_BASE_CFG["agent"]["plan"]["steps"] else "incomplete"


def _salvage_effort(effort: str, variants: list[str] | tuple[str, ...], *, trigger: str = "") -> str:
    lower_map = {opt.lower(): opt for opt in variants if isinstance(opt, str) and opt.strip()}
    if not lower_map:
        return effort
    cur = effort.lower()
    if trigger == "reasoning_exhausted":
        if not cur or cur not in OPENCODE_EFFORT_TIERS:
            candidates: tuple[str, ...] = ("low", "none", "medium")
        else:
            below = set(OPENCODE_EFFORT_TIERS[OPENCODE_EFFORT_TIERS.index(cur) + 1 :])
            candidates = tuple(tier for tier in OPENCODE_REASONING_SALVAGE_ORDER if tier in below)
    elif cur in OPENCODE_SALVAGE_STEP_DOWN_EFFORTS:
        candidates = OPENCODE_SALVAGE_EFFORT_ORDER
    else:
        return effort
    for candidate in candidates:
        if candidate in lower_map:
            return lower_map[candidate]
    return effort


def _salvage_opencode(
    req: Any,
    binary: str,
    model_flag: str,
    effort: str,
    title: str,
    parsed: dict[str, Any],
    provider_patch: dict[str, Any],
    *,
    local_cfg: dict[str, Any],
    trigger: str,
    variants: list[str] | tuple[str, ...] = (),
) -> str:
    salvage_path = req.work_dir / f"opencode-salvage-{req.job_id}.jsonl"
    salvage_cfg = build_opencode_config_json(provider_patch=provider_patch, salvage=True, local_cfg=local_cfg)
    salvage_env = pexec.build_child_env({"OPENCODE_CONFIG_CONTENT": salvage_cfg}, target_cli="opencode")
    salvage_effort = _salvage_effort(effort, variants, trigger=trigger)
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
    if salvage_effort:
        cmd += ["--variant", salvage_effort]
    requested = _unfinished(parsed["report"], req.lenses)
    prompt = "Use only the evidence already gathered. All tools are disabled. Follow the Brief's output language. "
    if trigger == "reasoning_exhausted":
        prompt += "Keep reasoning brief so the final report fits within the output limit. "
    if req.resume_session or req.previous_digest:
        prompt += "Answer the Follow-up directly with evidence or explain why it is Inconclusive."
    else:
        prompt += (
            "Write only the following Lens sections using the Brief's required format. "
            "Mark evidence gaps Uncovered. For clean checks, end with a line containing only No findings. "
            "Lens IDs: " + ", ".join(requested)
        )
    cmd += ["--", prompt]
    started = time.monotonic()
    s_trunc: list[bool] = []
    s_rc, s_err, s_to = pexec.run_stream_jsonl(
        cmd,
        cwd=req.repo_root,
        env=salvage_env,
        phase="salvaging",
        out_jsonl=salvage_path,
        timeout_sec=OPENCODE_SALVAGE_TIMEOUT_SEC,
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
        "timeout_sec": OPENCODE_SALVAGE_TIMEOUT_SEC,
        "steps": salvaged.get("steps"),
        "usage": salvaged.get("usage", {}),
        "exit_code": s_rc,
        "anomalies": s_anomalies,
    }
    if salvage_effort:
        parsed["salvage"]["effort"] = salvage_effort
    parsed["steps"] += salvaged["steps"]
    parsed["tool_calls"] += salvaged["tool_calls"]
    parsed["usage"] = {
        "scope": "round1+salvage",
        **{key: round(value + salvaged["usage"][key], 6) for key, value in parsed["usage"].items()},
    }
    _merge_salvage(req, parsed, salvaged, requested)
    if salvage_effort and salvage_effort != effort:
        prior = effort or "CLI default"
        return f"salvage effort stepped down ({prior}->{salvage_effort})"
    return ""


def _merge_salvage(req: Any, parsed: dict[str, Any], salvaged: dict[str, Any], requested: list[str]) -> None:
    outcome = parsed["salvage"]
    trigger = outcome["trigger"]
    dur = outcome["duration_sec"]
    text = salvaged["report"]
    if not text or salvaged["status"] not in ("success", "timeout_partial"):
        if salvaged["status"] == "timeout":
            failure = "timeout"
        elif outcome["exit_code"] or salvaged["stream_error"]:
            failure = "cli_error"
        else:
            failure = "empty_output" if not text else "incomplete_stream"
        outcome["failure_reason"] = failure
        parsed["anomalies"].append(f"opencode tool-free salvage ({trigger}, {dur}s): {failure}")
        return
    states = parsers.lens_coverage(text, requested)
    if (
        not (req.resume_session or req.previous_digest)
        and salvaged["status"] == "success"
        and any(state != "complete" for state in states.values())
    ):
        outcome["status"] = "incomplete"
    if parsed["report"]:
        if all(state == "missing" for state in states.values()):
            outcome["failure_reason"] = "timeout" if salvaged["status"] == "timeout_partial" else "missing_sections"
            parsed["anomalies"].append("opencode salvage still lacks the requested sections")
            return
        # A salvage preamble must not invalidate a preceding clean "No findings" section.
        combined = parsers.lens_coverage(parsed["report"], req.lenses)
        combined.update({lens: state for lens, state in states.items() if state != "missing"})
        parsed["lens_coverage"] = combined
        parsed["report"] += "\n\n" + text
    else:
        parsed["report"] = text
    parsed["status"] = "timeout_partial" if trigger in ("timeout", "timeout_partial") else salvaged["status"]
    parsed["anomalies"].append(f"opencode tool-free salvage ({trigger}, {dur}s) returned text")
