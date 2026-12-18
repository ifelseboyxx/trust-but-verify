"""Per-CLI JSONL stream line strippers for bounded non-blocking log capture."""

from __future__ import annotations

import json
from typing import Any

import progress


def _parse_json_line(raw_line: str) -> dict[str, Any] | None:
    line = raw_line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _dumps_compact(obj: Any) -> str | None:
    try:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    except RecursionError:
        return None


def strip_kimi_line(raw_line: str) -> str | None:
    obj = _parse_json_line(raw_line)
    if obj is None:
        return None
    if obj.get("role") == "tool":
        obj["content"] = "[stripped]"
    return _dumps_compact(obj)


def strip_claude_line(raw_line: str) -> str | None:
    obj = _parse_json_line(raw_line)
    if obj is None or obj.get("type") not in ("system", "assistant", "result"):
        return None
    if obj["type"] == "result" and "permission_denials" in obj:
        obj["permission_denials"] = bool(obj["permission_denials"])
    if obj["type"] == "assistant":
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        content = msg.get("content")
        blocks: list[dict[str, Any]] = []
        if isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    blocks.append({"type": "text", "text": str(block.get("text") or "")})
                elif btype == "tool_use":
                    blocks.append({"type": "tool_use", "name": str(block.get("name") or "")})
        return _dumps_compact(
            {
                "type": "assistant",
                "session_id": obj.get("session_id"),
                "message": {"model": msg.get("model"), "content": blocks},
            }
        )
    return _dumps_compact(obj)


def strip_opencode_line(raw_line: str) -> str | None:
    obj = _parse_json_line(raw_line)
    if obj is None or obj.get("type") not in ("text", "step_finish", "error", "tool_use"):
        return None
    if obj["type"] == "step_finish":
        progress.notify("step")
    if obj["type"] == "tool_use":
        part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        event = {
            "type": "tool_use",
            "timestamp": obj.get("timestamp"),
            "sessionID": obj.get("sessionID"),
            "tool": part.get("tool"),
            "status": state.get("status"),
            "error": state.get("error"),
        }
        # OpenCode wraps an unavailable tool as a completed "invalid" call.
        if event["tool"] == "invalid" and event["status"] == "completed":
            inputs = state.get("input")
            reason = inputs.get("error") if isinstance(inputs, dict) else None
            if (
                isinstance(reason, str)
                and inputs.get("tool") == "bash"
                and reason.startswith("Model tried to call unavailable tool 'bash'. Available tools:")
            ):
                event["unavailable_tool"] = "bash"
        return _dumps_compact(event)
    return _dumps_compact(obj)
