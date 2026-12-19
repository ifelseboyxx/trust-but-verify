"""Read-only adapter invocations for trust-but-verify reviewer CLIs."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import cli_adapters_extra
import exec_adapter
import grok_adapter
import models
import opencode_adapter
import parsers
import process_exec as pexec
import progress
import registry
import session_store
import stream_filters
import user_config

READ_TOOLS = ("Read", "Grep", "Glob")
READ_TOOLS_SYSTEM_PROMPT = (
    "Strictly read-only review mode: inspect repository source "
    "with Read/Grep/Glob only, make zero modifications, and follow the Output language specified in the Brief."
)

# A clock can touch prose in languages without spaces between words.
FOLLOW_UP_CLOCK = re.compile(r"(?<![A-Za-z0-9_./:-])(?:[A-Za-z]+:)?[0-9]{1,2}:[0-9]{2}(?![0-9])")
FOLLOW_UP_EVIDENCE = re.compile(
    r"(?<![\w./-])/?(?=[\w./-]*[^\W\d])[\w.-][\w./-]*:[1-9][0-9]*(?![A-Za-z0-9_/])"
    r"|(?<![A-Za-z0-9_])commit[ \t]+`?[a-fA-F0-9]{7,64}(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])Inconclusive(?![A-Za-z0-9_])\W*\w"
)


@dataclass
class AdapterRequest:
    job_id: str
    cli: str
    repo_root: Path
    work_dir: Path
    brief_path: Path | None = None
    diff_path: Path | None = None
    model: str = ""
    effort: str = ""
    depth: str = ""
    lenses: list[str] = field(default_factory=list)
    timeout_sec: int | None = None
    resume_session: str = ""
    followup_text: str = ""
    previous_digest: str = ""
    title: str = ""
    allow_nested_sandbox_fallback: bool = False
    config_path: Path | None = None
    targets: list[str] = field(default_factory=list)
    model_source: str = ""
    whole_repo: bool = False

    @property
    def whole_repo_cold(self) -> bool:
        return self.whole_repo and not (self.previous_digest or self.resume_session)

    def prompt_with_attachments(self) -> tuple[str, list[str]]:
        if self.resume_session:
            return self.followup_text, []
        if self.brief_path is None:
            raise ValueError(f"job {self.job_id}: missing valid brief_path")
        brief, *patches = session_store.stage_attachments(self.work_dir, self.brief_path, self.diff_path)
        diff_hint = f"Read {patches[0]} first. " if patches else ""
        prompt = (
            f"Follow the read-only review Brief at {brief}. {diff_hint}"
            "Inspect repository source read-only, make zero modifications, "
            "and follow the Output language specified in the Brief."
        )
        return prompt, ["--add-dir", str(brief.parent)]


def _optional_str(entry: dict[str, Any], key: str, job_id: str) -> str:
    raw = entry.get(key)
    if raw not in (None, "") and not isinstance(raw, str):
        raise ValueError(f"job {job_id}: {key} must be a string")
    return str(raw or "")


def parse_job_entry(
    entry: Any,
    idx: int,
    *,
    seen_ids: set[str],
    repo_root: Path,
    work_dir: Path,
    validate_file: Callable[[str, Path, str, str], Path],
    job_id_re: re.Pattern[str],
    max_timeout_sec: int,
    config_path: Path | None = None,
) -> AdapterRequest:
    if not isinstance(entry, dict) or not isinstance(entry.get("cli"), str) or not entry["cli"].strip():
        raise ValueError(f"job #{idx + 1} is missing a valid cli field")
    raw_id = entry.get("id")
    job_id = str(raw_id) if raw_id not in (None, "") else f"{entry['cli']}-{idx + 1}"
    if not job_id_re.match(job_id):
        raise ValueError(f"invalid job id (alphanumeric/._- only): {job_id!r}")
    if job_id in seen_ids:
        raise ValueError(f"duplicate job id in jobs.json: {job_id}")
    seen_ids.add(job_id)

    resume = _optional_str(entry, "resume_session", job_id).strip()
    if resume and not parsers.SESSION_ID_RE.match(resume):
        raise ValueError(f"job {job_id}: invalid resume_session format: {resume!r}")
    followup = _optional_str(entry, "followup_text", job_id)
    previous_digest = _optional_str(entry, "previous_digest", job_id)
    if resume and not previous_digest:
        raise ValueError(f"job {job_id}: Follow-up requires previous_digest from a clean run")
    if followup and not resume:
        raise ValueError(f"job {job_id}: followup_text requires resume_session")

    brief = validate_file(str(entry["brief_path"]), work_dir, "brief_path", job_id) if entry.get("brief_path") else None
    diff = validate_file(str(entry["diff_path"]), work_dir, "diff_path", job_id) if entry.get("diff_path") else None
    if not resume and brief is None:
        raise ValueError(f"job {job_id}: missing valid brief_path")
    if resume and not followup.strip():
        raise ValueError(f"job {job_id}: Follow-up requires followup_text")

    lenses_raw = entry.get("lenses")
    if (
        not isinstance(lenses_raw, list)
        or not lenses_raw
        or not all(isinstance(x, str) and x.strip() for x in lenses_raw)
    ):
        raise ValueError(f"job {job_id}: lenses must be a non-empty array of non-empty strings")
    lenses = [x.strip() for x in lenses_raw]

    depth_raw = entry.get("depth")
    depth = ""
    if depth_raw not in (None, ""):
        if not isinstance(depth_raw, str) or depth_raw.strip().lower() not in registry.DEPTH_TO_EFFORT:
            raise ValueError(f"job {job_id}: depth must be one of light, standard, deep")
        depth = depth_raw.strip().lower()

    timeout_raw = entry.get("timeout_sec")
    timeout_sec: int | None = None
    if timeout_raw is not None:
        bad_to = isinstance(timeout_raw, bool) or not isinstance(timeout_raw, int)
        if bad_to or not (1 <= timeout_raw <= max_timeout_sec):
            raise ValueError(f"job {job_id}: timeout_sec must be an integer between 1 and {max_timeout_sec}")
        timeout_sec = timeout_raw

    fallback_raw = entry.get("allow_nested_sandbox_fallback", False)
    if not isinstance(fallback_raw, bool):
        raise TypeError(f"job {job_id}: allow_nested_sandbox_fallback must be a boolean")
    whole_repo = entry.get("whole_repo", False)
    if not isinstance(whole_repo, bool):
        raise TypeError(f"job {job_id}: whole_repo must be a boolean")

    targets = entry.get("targets", [])
    if not isinstance(targets, list) or not all(
        isinstance(path, str)
        and path.strip()
        and "\0" not in path
        and not Path(path).is_absolute()
        and ".." not in Path(path).parts
        for path in targets
    ):
        raise ValueError(f"job {job_id}: targets must be repository-relative files")
    cli = entry["cli"].strip()
    model = _optional_str(entry, "model", job_id)
    model_source = _optional_str(entry, "model_source", job_id)
    if model_source:
        if not model.strip():
            raise ValueError(f"job {job_id}: model_source requires a model")
        sources = {"user config"}
        if cli == "opencode" and models.MODEL_ID.fullmatch(model):
            sources.update((models.OPENCODE_MODEL, models.OPENCODE_SMALL_MODEL, models.DISCOVERY))
        if previous_digest:
            sources.add("previous run")
        if model_source not in sources:
            raise ValueError(f"job {job_id}: invalid model_source for {cli}")
    return AdapterRequest(
        targets=targets,
        whole_repo=whole_repo,
        job_id=job_id,
        cli=cli,
        repo_root=repo_root,
        work_dir=work_dir,
        brief_path=brief,
        diff_path=diff,
        model=model,
        model_source=model_source,
        effort=_optional_str(entry, "effort", job_id),
        depth=depth,
        lenses=lenses,
        timeout_sec=timeout_sec,
        resume_session=resume,
        followup_text=followup,
        previous_digest=previous_digest,
        title=_optional_str(entry, "title", job_id),
        allow_nested_sandbox_fallback=fallback_raw,
        config_path=config_path,
    )


def build_job_result(
    req: AdapterRequest,
    *,
    cli: str,
    status: str = "failed",
    duration_sec: float = 0.0,
    exit_code: int = 1,
    **overrides: Any,
) -> dict[str, Any]:
    res: dict[str, Any] = {
        "id": req.job_id,
        "follow_up": bool(req.previous_digest or req.resume_session),
        "cli": cli,
        "status": status,
        "version": "",
        "session_id": "",
        "model": req.model or "CLI default",
        "model_source": req.model_source or ("explicit" if req.model else "CLI default"),
        "effort": req.effort or "CLI default",
        "effort_source": "explicit" if req.effort else "CLI default",
        "notes": [],
        "lenses": list(req.lenses),
        "missing_lenses": list(req.lenses),
        "lens_coverage": dict.fromkeys(req.lenses, "missing"),
        "duration_sec": duration_sec,
        "steps": None,
        "tool_calls": None,
        "usage": {},
        "anomalies": [],
        "report": "",
        "exit_code": exit_code,
    }
    if req.whole_repo_cold:
        res["whole_repo"] = True
    for key, val in overrides.items():
        if val is not None:
            res[key] = val
    res["anomalies"] = [pexec.redact_secrets(str(a)) for a in (res.get("anomalies") or [])]
    return res


def _resolve_provenance(
    parsed_val: str,
    configured_val: str,
    configured_source: str,
    local_val: str,
) -> tuple[str, str]:
    if parsed_val:
        return parsed_val, "parsed"
    if configured_val:
        return configured_val, configured_source or "explicit"
    if local_val:
        return local_val, "local config"
    return "CLI default", "CLI default"


def _run_claude_stream(
    cli: str,
    req: AdapterRequest,
    binary: str,
    timeout_sec: int,
    *,
    resolved_model: str,
    resolved_effort: str,
    local_model: str = "",
    rev_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del local_model, rev_cfg
    stream_path = req.work_dir / f"{cli}-stream-{req.job_id}.jsonl"
    cmd = [binary, "-p"]
    prompt, grants = req.prompt_with_attachments()
    if cli == "claude":
        cmd.append(prompt)
    cmd += [
        *grants,
        "--tools",
        ",".join(READ_TOOLS),
        "--permission-mode",
        "dontAsk" if cli == "codebuddy" else "plan",
        "--strict-mcp-config",
        "--append-system-prompt",
        READ_TOOLS_SYSTEM_PROMPT,
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    if cli == "codebuddy":
        # CodeBuddy 2.191.3 denied headless reads with --tools alone and still exited 0.
        cmd += [
            "--agent",
            "cli",
            "--setting-sources",
            "user",
            "--settings",
            json.dumps({"disableAllHooks": True, "permissions": {"allow": READ_TOOLS}}),
        ]
    if resolved_model:
        cmd += ["--model", resolved_model]
    if resolved_effort:
        cmd += ["--effort", resolved_effort]
    if req.resume_session:
        cmd += ["--resume", req.resume_session]

    if cli == "codebuddy":
        cmd += ["--", prompt]

    stream_trunc: list[bool] = []
    rc, stderr, timed_out = pexec.run_stream_jsonl(
        cmd,
        cwd=req.repo_root,
        env=pexec.build_child_env(target_cli=cli),
        out_jsonl=stream_path,
        timeout_sec=timeout_sec,
        transform=stream_filters.strip_claude_line,
        truncated_out=stream_trunc,
        root_dir=req.work_dir,
    )
    parsed = parsers.parse_claude_stream(rc, timed_out, stream_path, cli=cli)
    if cli == "codebuddy" and (parsed["permission_denied"] or set(parsed["tools"]) - set(READ_TOOLS)):
        parsed["status"] = "failed"
        parsed["anomalies"].append("codebuddy reported denied or out-of-scope tools")
    if stream_trunc:
        parsed["status"] = "failed"
        parsed["anomalies"].append(f"{cli} stream exceeded byte budget and was truncated")
    pexec.append_stderr_anomaly(parsed, stderr)
    parsed["version"] = pexec.get_cli_version(binary)
    parsed["notes"] = []
    parsed["exit_code"] = rc
    return parsed


DISPATCH = {
    "codex": partial(exec_adapter.run_exec, "codex"),
    "traecli": partial(exec_adapter.run_exec, "traecli"),
    "claude": partial(_run_claude_stream, "claude"),
    "opencode": opencode_adapter.run_opencode,
    "agy": cli_adapters_extra.run_agy,
    "grok": grok_adapter.run_grok,
    "kimi": cli_adapters_extra.run_kimi,
    "codebuddy": partial(_run_claude_stream, "codebuddy"),
    "mcode": cli_adapters_extra.run_mcode,
}


def resolve_local_defaults(cli: str, cfg: dict[str, Any]) -> tuple[str, str, dict[str, Any] | None]:
    """Read local CLI defaults once (uses opencode_adapter.read_opencode_config for opencode)."""
    if cli == "opencode":
        oc_cfg = opencode_adapter.read_opencode_config()
        oc_model = str(oc_cfg.get("model") or "") if isinstance(oc_cfg.get("model"), str) else ""
        return oc_model, "", oc_cfg
    probe_info = registry.probe_local_cli(cli, offline=True, cfg=cfg)
    return str(probe_info.get("local_config_model") or ""), str(probe_info.get("local_config_effort") or ""), None


def trae_whole_repo_effort(model: str, local_effort: str, effort: str, source: str) -> tuple[str, str]:
    # Inherited xhigh can spend the entire output budget on reasoning before the final report.
    family = model.casefold()
    if not effort and local_effort == "xhigh" and family.startswith("deepseek-") and family.endswith("-flash"):
        return "high", "whole_repo"
    return effort, source


def run_adapter(
    req: AdapterRequest,
    cfg: dict[str, Any] | None = None,
    *,
    catalog: models.Catalog | None = None,
    local_defaults: tuple[str, str, dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Execute one read-only adapter job and return normalized provenance + report."""
    loaded_cfg = cfg if cfg is not None else user_config.load_user_config(req.config_path)
    cli, resolved_model, model_source = registry.resolve_cli_and_model(req.cli, req.model, loaded_cfg)
    if cli not in DISPATCH:
        raise ValueError(f"unsupported reviewer CLI: {req.cli} (available: {', '.join(DISPATCH)})")
    rev_cfg = (loaded_cfg.get("reviewers") or {}).get(cli) or {}

    local_model, local_effort, oc_local_cfg = (
        local_defaults if local_defaults is not None else resolve_local_defaults(cli, loaded_cfg)
    )

    budget = registry.lens_budget_for(cli, resolved_model or local_model, loaded_cfg, whole_repo=req.whole_repo_cold)
    if len(req.lenses) > budget:
        return build_job_result(
            req,
            cli=cli,
            status="failed",
            exit_code=1,
            anomalies=[f"requested {len(req.lenses)} lenses exceeds lens budget ({budget}) for {cli}"],
        )

    binary = registry.resolve_binary(cli, loaded_cfg)
    if not binary:
        return build_job_result(
            req,
            cli=cli,
            status="failed",
            exit_code=127,
            anomalies=[f"binary not found for {cli}; check installation and PATH"],
        )

    resolved_effort, effort_source = registry.resolve_effort(cli, req.effort, req.depth, loaded_cfg)
    if cli == "traecli" and req.whole_repo_cold:
        resolved_effort, effort_source = trae_whole_repo_effort(
            resolved_model or local_model, local_effort, resolved_effort, effort_source
        )
    timeout_sec, timeout_source = registry.resolve_timeout(
        cli, resolved_model or local_model, len(req.lenses), loaded_cfg, req.timeout_sec, whole_repo=req.whole_repo_cold
    )
    progress.notify(
        "settings",
        model=resolved_model or local_model or "CLI default",
        effort=(resolved_effort if cli != "kimi" else "") or local_effort or "CLI default",
        timeout_sec=timeout_sec,
    )
    started = time.monotonic()
    dispatch_kwargs: dict[str, Any] = {
        "resolved_model": resolved_model,
        "resolved_effort": resolved_effort,
        "local_model": local_model,
        "rev_cfg": rev_cfg,
    }
    if cli == "opencode":
        dispatch_kwargs.update(local_cfg=oc_local_cfg, catalog=catalog)
    if cli == "traecli":
        # --ignore-user-config isolates hooks and MCP. Restore only the selected model and effort.
        dispatch_kwargs.update(
            resolved_model=resolved_model or local_model, resolved_effort=resolved_effort or local_effort
        )
    raw = DISPATCH[cli](req, binary, timeout_sec, **dispatch_kwargs)
    duration = round(time.monotonic() - started, 1)

    report = str(raw.get("report") or "")
    status = str(raw.get("status") or "failed")
    anomalies = list(raw.get("anomalies", []))
    if req.resume_session or req.previous_digest:
        # The Host checks the verdict itself in Output language.
        anchor = FOLLOW_UP_EVIDENCE.search(FOLLOW_UP_CLOCK.sub(" ", report))
        missing = [] if status in ("success", "timeout_partial") and anchor else list(req.lenses)
        coverage = dict.fromkeys(req.lenses, "missing" if missing else "complete")
        if status == "success" and not anchor:
            anomalies.append("Follow-up lacks an evidence anchor or Inconclusive explanation")
    else:
        coverage = raw.get("lens_coverage") or parsers.lens_coverage(report, req.lenses)
        missing = parsers.undelivered(coverage)
        if missing and status in ("success", "timeout_partial"):
            anomalies.append(f"missing or malformed Lens sections: {', '.join(missing)}")

    if status == "success" and missing:
        status = "incomplete"
    eff_used = raw.get("effective_effort", resolved_effort)
    model_val, model_src = _resolve_provenance(
        str(raw.get("model") or ""),
        resolved_model,
        req.model_source or model_source,
        str(raw.get("local_model") or local_model),
    )
    effort_val, effort_src = _resolve_provenance(
        str(raw.get("effort") or raw.get("parsed_effort") or ""),
        eff_used,
        effort_source,
        str(raw.get("local_effort") or local_effort),
    )

    return build_job_result(
        req,
        cli=cli,
        status=status,
        duration_sec=duration,
        timeout_sec=timeout_sec,
        timeout_source=timeout_source,
        output_issue=raw.get("output_issue"),
        exit_code=int(raw.get("exit_code", 1)),
        version=raw.get("version", ""),
        session_id=raw.get("session_id", ""),
        model=model_val,
        model_source=model_src,
        effort=effort_val,
        effort_source=effort_src,
        notes=raw.get("notes", []),
        missing_lenses=[lens for lens, state in coverage.items() if state == "missing"],
        lens_coverage=coverage,
        stop_reason=raw.get("stop_reason"),
        retry=raw.get("retry"),
        steps=raw.get("steps"),
        tool_calls=raw.get("tool_calls"),
        usage=raw.get("usage", {}),
        anomalies=anomalies,
        report=report,
        salvage=raw.get("salvage"),
        codex_input_mode=raw.get("codex_input_mode"),
        traecli_input_mode=raw.get("traecli_input_mode"),
        nested_sandbox_blocked=raw.get("nested_sandbox_blocked"),
    )
