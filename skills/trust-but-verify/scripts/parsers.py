"""Pure output and stream parsers for trust-but-verify CLI adapters."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CODEX_SANDBOX_INIT_RE = re.compile(
    r"\bsandbox_apply:|\bsandbox-exec[^\n]*Operation not permitted|\bbwrap: "
    r"|\b(?:seatbelt|landlock)\b[^\n]*(?:failed|denied|not permitted|not supported|unavailable)"
    r"|\bfailed to (?:initialize|apply|enable) (?:seatbelt|landlock)\b",
    re.IGNORECASE,
)
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$")
MAX_STREAM_PARSE_BYTES = 16 * 1024 * 1024
MAX_OPENCODE_ANOMALIES = 5


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def sanitize_session_id(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    val = raw.strip()
    return val if SESSION_ID_RE.match(val) else ""


LENS_HEADER = re.compile(r"(?im)^#{2,4}[ \t]+Lens:[ \t]*([\w-]+)[ \t]*$")
LIST_PREFIX = re.compile(r"^(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)+")
FINDING_START = re.compile(r"(?m)^\[P[0-3]\][ \t]*")
FINDING_FIELDS = ("Location", "Problem", "Evidence", "Target state", "Verification")


def _complete_section(body: str) -> bool:
    # A Markdown separator before the next Lens is outside the clean verdict.
    body = re.sub(r"(?m)^-{3,}\s*\Z", "", body)
    if re.search(r"(?m)^\[P[0-3]?$", body):
        return False
    parts = FINDING_START.split(body)
    if not re.search(r"(?m)^Inspected scope:[ \t]*(?:\n(?![A-Za-z ]+:|No findings|#)[ \t]*)?\S", parts[0]):
        return False
    if len(parts) == 1:
        return bool(re.search(r"(?m)^(?:Findings:[ \t]*)?No findings[.]?\Z", body.rstrip()))
    return all(
        finding
        and not finding.startswith("\n")
        and all(re.search(rf"(?m)^{field}:[ \t]*\S", finding) for field in FINDING_FIELDS)
        for finding in parts[1:]
    )


def lens_coverage(report: str, expected_lenses: list[str]) -> dict[str, str]:
    # Quoted examples inside fenced blocks cannot establish coverage.
    lines = []
    fence = ""
    for line in report.splitlines():
        text = line.strip()
        if fence:
            if text.startswith(fence) and not text.strip(fence[0]):
                fence = ""
            continue
        text = LIST_PREFIX.sub("", text)
        if text.startswith(("```", "~~~")):
            fence = text[: len(text) - len(text.lstrip(text[0]))]
        else:
            lines.append(text.replace("`", "").replace("**", ""))
    sections = LENS_HEADER.split("\n".join(lines))
    states = {}
    for lens, body in zip(sections[1::2], sections[2::2]):
        key = lens.lower()
        if re.search(r"(?m)^(?:#{1,6}[ \t]+|Findings:[ \t]*|\|[^\n]*?\|[ \t]*)?Uncovered\b", body):
            states[key] = "partial"
        elif states.get(key) != "partial":
            states[key] = "complete" if _complete_section(body) else "malformed"
    return {lens: states.get(lens.lower(), "missing") for lens in expected_lenses}


def _iter_bounded_events(path: Path, max_bytes: int = MAX_STREAM_PARSE_BYTES):
    seen = 0
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            seen += len(raw_line.encode("utf-8", errors="replace"))
            if seen > max_bytes:
                break
            try:
                ev = json.loads(raw_line.strip())
            except (ValueError, RecursionError):
                continue
            if isinstance(ev, dict):
                yield ev


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse JSON object from clean JSON or mixed stdout (last top-level dict)."""
    cleaned = text.strip()
    if not cleaned:
        return {}
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, RecursionError):
        pass
    decoder = json.JSONDecoder()
    last_obj: dict[str, Any] = {}
    pos = 0
    length = len(cleaned)
    while pos < length:
        idx = cleaned.find("{", pos)
        if idx == -1:
            break
        try:
            obj, end = decoder.raw_decode(cleaned, idx)
        except (ValueError, RecursionError):
            pos = idx + 1
            continue
        if isinstance(obj, dict):
            last_obj = obj
        pos = max(end, idx + 1)
    return last_obj


def parse_exec_output(cli: str, exit_code: int, timed_out: bool, stderr_text: str, out_md_text: str) -> dict[str, Any]:
    clean_err = strip_ansi(stderr_text)
    # TRAE echoes the prompt and tool output after its startup banner.
    metadata = clean_err
    if cli == "traecli":
        banner = re.search(r"^TRAE CLI v\S+\n--------\n.*?^--------$", clean_err, re.MULTILINE | re.DOTALL)
        metadata = banner.group() if banner else ""
    version_m = re.search(r"^((?:OpenAI Codex|TRAE CLI) v\S+)", metadata, re.MULTILINE)
    sid_m = re.search(r"^session id:\s*(\S+)", metadata, re.MULTILINE)
    model_m = re.search(r"^model:[ \t]*(.+)$", metadata, re.MULTILINE)
    effort_m = re.search(r"^reasoning effort:\s*(\S+)", metadata, re.MULTILINE)
    sandbox_m = re.search(r"^sandbox:\s*(.+)$", metadata, re.MULTILINE)

    report = out_md_text.strip()
    sandbox_blocked = bool((exit_code != 0 or not report) and CODEX_SANDBOX_INIT_RE.search(clean_err))

    if timed_out:
        status = "timeout_partial" if report else "timeout"
    else:
        status = "success" if exit_code == 0 and report and not sandbox_blocked else "failed"

    anomalies: list[str] = []
    if sandbox_blocked:
        anomalies.append(f"{cli} sandbox initialization blocked or produced no output")
    if timed_out:
        suffix = " (preserved partial -o report)" if report else " (no report output)"
        anomalies.append(f"{cli} reached wall-clock timeout" + suffix)
    elif exit_code != 0 and status == "failed":
        anomalies.append(f"{cli} exited with code {exit_code}")

    result = {
        "status": status,
        "version": version_m.group(1) if version_m else "",
        "session_id": sanitize_session_id(sid_m.group(1) if sid_m else ""),
        "model": model_m.group(1) if model_m else "",
        "effort": effort_m.group(1) if effort_m else "",
        "sandbox": sandbox_m.group(1).strip() if sandbox_m else "",
        "report": report,
        "anomalies": anomalies,
    }
    restricted = result["sandbox"] == "read-only" and "approval: never" in metadata.splitlines()
    if cli == "traecli" and report and not restricted:
        result["status"] = "failed"
        anomalies.append("traecli did not confirm --sandbox read-only and --ask-for-approval never")
    if cli == "codex" and sandbox_blocked and status == "failed" and not report:
        result["nested_sandbox_blocked"] = True
    return result


def parse_claude_stream(exit_code: int, timed_out: bool, stream_path: Path, *, cli: str) -> dict[str, Any]:
    session_id = ""
    model = ""
    steps = 0
    tools: list[str] = []
    permission_denied = False
    text_parts: list[str] = []
    final_result = ""
    is_error = False
    error_detail = ""
    usage: dict[str, Any] = {}

    if stream_path.is_file():
        for ev in _iter_bounded_events(stream_path):
            if not session_id and ev.get("session_id"):
                session_id = sanitize_session_id(str(ev["session_id"]))
            ev_type = ev.get("type")
            if ev_type == "system":
                if not model and isinstance(ev.get("model"), str) and ev["model"].strip():
                    model = ev["model"].strip()
            elif ev_type == "assistant":
                steps += 1
                msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
                if not model and isinstance(msg.get("model"), str) and msg["model"].strip():
                    model = msg["model"].strip()
                content = msg.get("content")
                if isinstance(content, list):
                    for block in content:
                        if not isinstance(block, dict):
                            continue
                        if block.get("type") == "tool_use":
                            tools.append(str(block.get("name") or ""))
                        elif block.get("type") == "text":
                            chunk = str(block.get("text") or "").strip()
                            if chunk:
                                text_parts.append(chunk)
            elif ev_type == "result":
                permission_denied |= bool(ev.get("permission_denials"))
                if isinstance(ev.get("num_turns"), int):
                    steps = ev["num_turns"]
                if isinstance(ev.get("result"), str) and ev["result"].strip():
                    final_result = ev["result"].strip()
                if ev.get("is_error") or ev.get("subtype") == "error":
                    is_error = True
                    error_detail = str(ev.get("error") or ev.get("result") or "")[:200]
                if isinstance(ev.get("usage"), dict):
                    usage = dict(ev["usage"])
                if isinstance(ev.get("total_cost_usd"), (int, float)):
                    usage["cost_usd"] = round(float(ev["total_cost_usd"]), 6)
                model_usage = ev.get("modelUsage")
                if not model and isinstance(model_usage, dict) and model_usage:
                    model = next(iter(model_usage.keys()))

    report = final_result or "\n\n".join(text_parts).strip()
    if timed_out or exit_code == 124:
        status = "timeout_partial" if report and not is_error else "timeout"
    elif exit_code == 0 and report and not is_error:
        status = "success"
    else:
        status = "failed"

    anomalies: list[str] = []
    if status == "timeout_partial":
        anomalies.append(f"{cli} timed out (preserved partial stream-json text)")
    elif status == "timeout":
        anomalies.append(f"{cli} timed out with no text output")
    elif status == "failed":
        anomalies.append(f"{cli} failed: {error_detail or f'exit={exit_code}'}")

    return {
        "status": status,
        "session_id": session_id,
        "model": model,
        "steps": steps or None,
        "tool_calls": len(tools),
        "tools": tools,
        "permission_denied": permission_denied,
        "usage": usage,
        "report": report,
        "anomalies": anomalies,
    }


def parse_kimi_stream(exit_code: int, timed_out: bool, stream_path: Path) -> dict[str, Any]:
    version = ""
    session_id = ""
    steps = 0
    tool_calls = 0
    text_parts: list[str] = []

    if stream_path.is_file():
        for ev in _iter_bounded_events(stream_path):
            role = ev.get("role")
            if role == "meta":
                ev_type = ev.get("type")
                if ev_type == "system.version":
                    version = str(ev.get("version") or ev.get("content") or "")
                elif ev_type == "session.resume_hint":
                    session_id = sanitize_session_id(str(ev.get("session_id") or ""))
            elif role == "assistant":
                steps += 1
                calls = ev.get("tool_calls")
                if isinstance(calls, list):
                    tool_calls += len(calls)
                content = ev.get("content")
                if isinstance(content, str) and content.strip():
                    text_parts.append(content.strip())
                elif isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict) and item.get("type") == "text":
                            chunk = str(item.get("text") or "").strip()
                            if chunk:
                                text_parts.append(chunk)

    report = "\n\n".join(text_parts).strip()
    if timed_out or exit_code == 124:
        status = "timeout_partial" if report else "timeout"
    elif exit_code == 0 and report:
        status = "success"
    else:
        status = "failed"

    anomalies: list[str] = []
    if status == "timeout_partial":
        anomalies.append("kimi timed out (preserved partial stream-json text)")
    elif status == "timeout":
        anomalies.append("kimi timed out with no text output")
    elif status == "failed":
        anomalies.append(f"kimi exited with code {exit_code}")

    return {
        "status": status,
        "version": version,
        "session_id": session_id,
        "steps": steps,
        "tool_calls": tool_calls,
        "report": report,
        "anomalies": anomalies,
    }


def parse_agy_output(exit_code: int, timed_out: bool, raw_json: str) -> dict[str, Any]:
    data = extract_json_object(raw_json)
    denied = data.get("denied_actions") or []
    report = str(data.get("response") or "").strip()
    api_status = str(data.get("status") or "")
    anomalies: list[str] = []

    if denied:
        anomalies.append(f"agy denied headless actions: {denied[:5]}")
    if data.get("error"):
        anomalies.append(f"agy error: {str(data['error'])[:200]}")

    is_timeout = timed_out or exit_code == 124 or api_status.lower() in ("timeout", "timed_out")
    if is_timeout:
        status = "timeout_partial" if report and not denied else "timeout"
        if not anomalies:
            suffix = " (preserved partial response)" if status == "timeout_partial" else " (no response)"
            anomalies.append("agy timed out" + suffix)
    elif exit_code == 0 and api_status == "SUCCESS" and report and not denied:
        status = "success"
    else:
        status = "failed"
        if not anomalies:
            anomalies.append(f"agy failed (exit={exit_code}, status={api_status or 'unknown'})")

    return {
        "status": status,
        "session_id": sanitize_session_id(str(data.get("conversation_id") or "")),
        "steps": data.get("num_turns"),
        "usage": data.get("usage") if isinstance(data.get("usage"), dict) else {},
        "report": report,
        "anomalies": anomalies,
    }


def parse_mcode_output(
    exit_code: int,
    timed_out: bool,
    result_json: str,
    out_md_text: str,
) -> dict[str, Any]:
    data = extract_json_object(result_json)
    api_status = str(data.get("status") or "")
    report = out_md_text.strip() or str(data.get("output") or data.get("result") or "").strip()
    model_obj = data.get("model") if isinstance(data.get("model"), dict) else {}
    provider_id = str(model_obj.get("providerId") or "")
    model_id = str(model_obj.get("modelId") or "")
    resolved_model = f"{provider_id}/{model_id}".strip("/") if (provider_id or model_id) else ""

    anomalies: list[str] = []
    if timed_out or exit_code == 124 or api_status.lower() in ("timeout", "timed_out"):
        status = "timeout_partial" if report else "timeout"
        suffix = " (preserved partial report)" if report else " (no -o report)"
        anomalies.append("mcode timed out" + suffix)
    elif exit_code == 0 and api_status == "succeeded" and report:
        status = "success"
    else:
        status = "failed"
        err = data.get("error") or f"exit={exit_code}, status={api_status or 'unknown'}"
        anomalies.append(f"mcode failed: {str(err)[:200]}")

    return {
        "status": status,
        "session_id": sanitize_session_id(str(data.get("sessionId") or "")),
        "model": resolved_model,
        "usage": data.get("usage") if isinstance(data.get("usage"), dict) else {},
        "report": report,
        "anomalies": anomalies,
    }


def _first_str(*values: Any) -> str:
    return next((v.strip() for v in values if isinstance(v, str) and v.strip()), "")


def _format_opencode_error(ev: dict[str, Any]) -> str:
    raw = ev.get("error")
    if isinstance(raw, dict):
        name = _first_str(raw.get("name"))
        data = raw.get("data")
        msg = _first_str(data.get("message") if isinstance(data, dict) else None, raw.get("message"))
        if msg.startswith("{"):
            try:
                inner = json.loads(msg)
            except (ValueError, RecursionError):
                inner = None
            if isinstance(inner, dict):
                nested = inner.get("error")
                nested_msg = nested.get("message") if isinstance(nested, dict) else None
                msg = _first_str(inner.get("message"), nested_msg) or msg
        if msg:
            return f"{name}: {msg}" if name else msg
        if name:
            return name
    return str(raw or ev)


def parse_opencode_stream(exit_code: int, timed_out: bool, stream_path: Path) -> dict[str, Any]:
    session_id = ""
    read_evidence = False
    unavailable_bash = 0
    unavailable_tool_loop = False
    steps = 0
    tool_calls = 0
    text_parts: list[str] = []
    tool_errors: list[str] = []
    stream_errors: list[str] = []
    tokens_in = 0
    tokens_out = 0
    tokens_reasoning = 0
    total_cost = 0.0

    if stream_path.is_file():
        for ev in _iter_bounded_events(stream_path):
            if not session_id and ev.get("sessionID"):
                session_id = sanitize_session_id(str(ev["sessionID"]))
            ev_type = ev.get("type")
            same_session = ev.get("sessionID") == session_id
            unavailable_tool_loop = ev_type == "error" and same_session and read_evidence and unavailable_bash == 2
            if ev_type == "tool_use" and same_session and ev.get("unavailable_tool") == "bash":
                unavailable_bash += 1
                if unavailable_bash == 2:
                    tool_errors.insert(0, "opencode tool unavailable: bash")
            else:
                unavailable_bash = 0
            if ev_type == "text":
                part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
                text = str(part.get("text") or ev.get("text") or "").strip()
                if text:
                    text_parts.append(text)
            elif ev_type == "step_finish":
                steps += 1
                part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
                toks = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
                tokens_in += int(toks.get("input") or 0)
                tokens_out += int(toks.get("output") or 0)
                tokens_reasoning += int(toks.get("reasoning") or 0)
                total_cost += float(part.get("cost") or 0.0)
            elif ev_type == "tool_use":
                tool_calls += 1
                err = ev.get("error")
                if err:
                    tool_errors.append(f"tool {ev.get('tool')}: {str(err)[:160]}")
                elif same_session and ev.get("status") == "completed" and ev.get("tool") in ("read", "grep"):
                    read_evidence = True
            elif ev_type == "error":
                stream_errors.append(_format_opencode_error(ev)[:4096])

    report = "\n\n".join(text_parts).strip()
    if timed_out or exit_code == 124:
        status = "timeout_partial" if report else "timeout"
    elif exit_code == 0 and steps > 0 and report and not stream_errors:
        status = "success"
    else:
        status = "failed"

    anomalies = ([err[:260] for err in stream_errors] + tool_errors)[:MAX_OPENCODE_ANOMALIES]
    if status == "timeout_partial":
        anomalies.append("opencode timed out (preserved partial text events)")
    elif status == "timeout":
        anomalies.append("opencode timed out with 0 bytes of report text")
    elif status == "failed" and not anomalies:
        anomalies.append(f"opencode exited with code {exit_code} (steps={steps})")

    return {
        "status": status,
        "session_id": session_id,
        "steps": steps,
        "stream_error": bool(stream_errors),
        "unavailable_tool_loop": unavailable_tool_loop,
        "stream_errors": stream_errors,
        "tool_calls": tool_calls,
        "usage": {
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "reasoning_tokens": tokens_reasoning,
            "cost": round(total_cost, 6),
        },
        "report": report,
        "anomalies": anomalies,
    }
