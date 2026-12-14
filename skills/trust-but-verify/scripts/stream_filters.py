"""Per-CLI JSONL stream line strippers for bounded non-blocking log capture."""

from __future__ import annotations

import json
from typing import Any

import progress


def _parse_json_line(raw_line: str) -> Any:
    line = raw_line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except ValueError:
        return None


def _dumps_compact(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def strip_kimi_line(raw_line: str) -> str | None:
    obj = _parse_json_line(raw_line)
    if obj is None:
        return None
    if isinstance(obj, dict) and obj.get("role") == "tool":
        obj["content"] = "[stripped]"
    return _dumps_compact(obj)


def strip_claude_line(raw_line: str) -> str | None:
    obj = _parse_json_line(raw_line)
    if not isinstance(obj, dict) or obj.get("type") not in ("system", "assistant", "result"):
        return None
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
    if not isinstance(obj, dict) or obj.get("type") not in ("text", "step_finish", "error", "tool_use"):
        return None
    if obj["type"] == "step_finish":
        progress.notify("step")
    if obj["type"] == "tool_use":
        part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        return _dumps_compact(
            {
                "type": "tool_use",
                "timestamp": obj.get("timestamp"),
                "sessionID": obj.get("sessionID"),
                "tool": part.get("tool"),
                "status": state.get("status"),
                "error": state.get("error"),
            }
        )
    return _dumps_compact(obj)
