"""Read-only adapter invocations for agy, kimi, mcode (experimental), and grok."""

from __future__ import annotations

import json
import secrets
from typing import Any

import parsers
import process_exec as pexec
import registry
import safe_io
import session_store
import stream_filters


def run_agy(
    req: Any,
    binary: str,
    timeout_sec: int,
    *,
    resolved_model: str,
    resolved_effort: str,
    local_model: str = "",
    rev_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del rev_cfg
    settings_path = req.work_dir / f"agy-settings-{req.job_id}.json"
    settings = {
        "permissions": {
            "allow": [f"command(regex:{registry.AGY_READONLY_CMD_REGEX})"],
            "deny": [
                "write_file(*)",
                "edit_file(*)",
                "search_web(*)",
                "read_url(*)",
                "invoke_subagent(*)",
                "define_subagent(*)",
                "run_workflow(*)",
                "swarm(*)",
                "mcp(*)",
            ],
        }
    }
    session_store.write_safe_text(
        settings_path, json.dumps(settings, ensure_ascii=False, indent=2), root_dir=req.work_dir
    )

    diff_hint = f"Read {req.diff_path} first, " if req.diff_path else ""
    prompt = (
        req.followup_text
        if req.resume_session
        else (
            f"Follow the read-only review Brief at {req.brief_path}. {diff_hint}"
            "make zero modifications, and follow the Output language specified in the Brief."
        )
    )
    cmd = [
        binary,
        "-p",
        prompt,
        "--mode",
        "plan",
        "--disable-slash-commands",
        "--add-dir",
        str(req.work_dir),
        "--settings",
        str(settings_path),
        "--print-timeout",
        f"{timeout_sec}s",
        "--output-format",
        "json",
    ]
    if resolved_model:
        cmd += ["--model", resolved_model]

    model_for_suffix = resolved_model or local_model
    suffix_effort = registry.extract_agy_effort_suffix(model_for_suffix)
    notes: list[str] = []
    effective_effort = resolved_effort
    if resolved_effort and suffix_effort:
        effective_effort = ""
        if resolved_effort != suffix_effort:
            if resolved_model:
                notes.append(f"model suffix overrides effort ({resolved_effort}->{suffix_effort})")
            else:
                label = req.depth or resolved_effort
                notes.append(f"local config ({label} ignored: model encodes {suffix_effort})")
    elif resolved_effort:
        cmd += ["--effort", resolved_effort]

    if req.resume_session:
        cmd += ["-r", req.resume_session]

    cap_trunc: list[bool] = []
    rc, stdout, stderr, timed_out = pexec.run_capture(
        cmd,
        cwd=req.repo_root,
        env=pexec.build_child_env(target_cli="agy"),
        stdin_text=None,
        timeout_sec=timeout_sec + 30,
        truncated_out=cap_trunc,
    )
    parsed = parsers.parse_agy_output(rc, timed_out, stdout)
    if cap_trunc:
        parsed["anomalies"].append("agy output exceeded byte budget and was truncated")
    pexec.append_stderr_anomaly(parsed, stderr)
    parsed["version"] = pexec.get_cli_version(binary)
    parsed["effective_effort"] = effective_effort
    parsed["parsed_effort"] = suffix_effort if (resolved_model and suffix_effort) else ""
    parsed["notes"] = notes
    parsed["exit_code"] = rc
    return parsed


def run_kimi(
    req: Any,
    binary: str,
    timeout_sec: int,
    *,
    resolved_model: str,
    resolved_effort: str,
    local_model: str = "",
    rev_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del local_model, rev_cfg
    stream_path = req.work_dir / f"kimi-stream-{req.job_id}.jsonl"
    if req.resume_session:
        # Kimi CLI forbids combining --agent-file with -S/--session; follow-ups inherit the Cold-review agent profile.
        cmd = [binary, "-S", req.resume_session]
        if resolved_model:
            cmd += ["-m", resolved_model]
        cmd += ["-p", req.followup_text, "--output-format", "stream-json"]
    else:
        agent_md = req.work_dir / f"kimi-agent-{req.job_id}.md"
        session_store.write_safe_text(agent_md, registry.KIMI_AGENT_MD, root_dir=req.work_dir)
        diff_hint = f"Read {req.diff_path} first, " if req.diff_path else ""
        prompt = (
            f"Follow the read-only review Brief at {req.brief_path}. {diff_hint}"
            "make zero modifications, and follow the Output language specified in the Brief."
        )
        cmd = [binary, "--agent-file", str(agent_md)]
        if resolved_model:
            cmd += ["-m", resolved_model]
        cmd += ["--add-dir", str(req.work_dir), "-p", prompt, "--output-format", "stream-json"]

    stream_trunc: list[bool] = []
    rc, stderr, timed_out = pexec.run_stream_jsonl(
        cmd,
        cwd=req.repo_root,
        env=pexec.build_child_env(target_cli="kimi"),
        out_jsonl=stream_path,
        timeout_sec=timeout_sec,
        transform=stream_filters.strip_kimi_line,
        truncated_out=stream_trunc,
        root_dir=req.work_dir,
    )
    parsed = parsers.parse_kimi_stream(rc, timed_out, stream_path)
    if stream_trunc:
        parsed["anomalies"].append("kimi stream exceeded byte budget and was truncated")
    pexec.append_stderr_anomaly(parsed, stderr)
    notes: list[str] = []
    if resolved_effort:
        label = req.depth or resolved_effort
        notes.append(f"local config ({label} ignored: kimi has no CLI effort flag)")
    parsed["effective_effort"] = ""
    parsed["notes"] = notes
    parsed["exit_code"] = rc
    return parsed


def run_mcode(
    req: Any,
    binary: str,
    timeout_sec: int,
    *,
    resolved_model: str,
    resolved_effort: str,
    local_model: str = "",
    rev_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del local_model, rev_cfg
    out_md = safe_io.prepare_external_output_file(
        req.work_dir / f"mcode-out-{req.job_id}-{secrets.token_hex(4)}.md", root_dir=req.work_dir
    )
    notes: list[str] = []
    effort_to_pass = resolved_effort
    if resolved_effort:
        opts = registry.mcode_effort_options(resolved_model)
        if opts is not None:
            if not opts:
                effort_to_pass = ""
                notes.append(f"model declares no effortOptions ({resolved_effort} omitted)")
            else:
                effort_to_pass, clamp_note = registry.clamp_effort(resolved_effort, opts)
                if clamp_note:
                    notes.append(clamp_note)

    cmd = [
        binary,
        "exec",
        "--cwd",
        str(req.repo_root),
        "--timeout",
        f"{timeout_sec}s",
        "--append-system-prompt",
        registry.MCODE_APPEND_SYSTEM_PROMPT,
        "--output-format",
        "json",
        "-o",
        str(out_md),
    ]
    if resolved_model:
        cmd += ["--model", resolved_model]
    if effort_to_pass:
        cmd += ["--effort", effort_to_pass]
    if req.resume_session:
        cmd += ["--session", req.resume_session, "--input", "-"]
        stdin_text = req.followup_text
    else:
        cmd += ["--input", "-"]
        stdin_text = req.brief_path.read_text(encoding="utf-8") if req.brief_path else ""

    cap_trunc: list[bool] = []
    rc, stdout, stderr, timed_out = pexec.run_capture(
        cmd,
        cwd=req.repo_root,
        env=pexec.build_child_env(target_cli="mcode"),
        stdin_text=stdin_text,
        timeout_sec=timeout_sec + 30,
        truncated_out=cap_trunc,
    )
    out_text, out_trunc = pexec.read_bounded_text(out_md)
    parsed = parsers.parse_mcode_output(rc, timed_out, stdout, out_text)
    if cap_trunc or out_trunc:
        parsed["anomalies"].append("mcode output exceeded byte budget and was truncated")
    pexec.append_stderr_anomaly(parsed, stderr)
    parsed["version"] = pexec.get_cli_version(binary)
    parsed["effective_effort"] = effort_to_pass
    parsed["notes"] = notes
    parsed["exit_code"] = rc
    return parsed


def run_grok(
    req: Any,
    binary: str,
    timeout_sec: int,
    *,
    resolved_model: str,
    resolved_effort: str,
    local_model: str = "",
    rev_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    del local_model, rev_cfg
    cmd = [
        binary,
        "--cwd",
        str(req.repo_root),
        "--add-dir",
        str(req.work_dir),
        "--permission-mode",
        "plan",
        "--disable-web-search",
        "--no-subagents",
        "--no-memory",
        "--disallowed-tools",
        registry.GROK_DISALLOWED_TOOLS,
        "--output-format",
        "json",
    ]
    if resolved_model:
        cmd += ["-m", resolved_model]
    if resolved_effort:
        cmd += ["--reasoning-effort", resolved_effort]
    if req.resume_session:
        cmd += ["-r", req.resume_session, "-p", req.followup_text]
    else:
        cmd += ["--prompt-file", str(req.brief_path)]

    cap_trunc: list[bool] = []
    rc, stdout, stderr, timed_out = pexec.run_capture(
        cmd,
        cwd=req.repo_root,
        env=pexec.build_child_env(target_cli="grok"),
        stdin_text=None,
        timeout_sec=timeout_sec,
        truncated_out=cap_trunc,
    )
    parsed = parsers.parse_grok_output(rc, timed_out, stdout)
    if cap_trunc:
        parsed["anomalies"].append("grok output exceeded byte budget and was truncated")
    pexec.append_stderr_anomaly(parsed, stderr)
    parsed["version"] = pexec.get_cli_version(binary)
    parsed["notes"] = []
    parsed["exit_code"] = rc
    return parsed
