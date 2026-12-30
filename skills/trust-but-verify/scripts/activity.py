"""Turn each Reviewer CLI's live output into the tool and target it is working on."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, NamedTuple

import redaction
import stream_filters

MAX_LINE_BYTES = 2 * 1024 * 1024
MAX_TARGET_CHARS = 60
EXEC_CLIS = ("codex", "traecli")
KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("run", re.compile(r"bash|shell|command|exec|terminal", re.IGNORECASE)),
    ("edit", re.compile(r"write|edit|replace|patch|create|delete", re.IGNORECASE)),
    ("search", re.compile(r"grep|search|glob|find|list|\bls\b|outline", re.IGNORECASE)),
    ("read", re.compile(r"read|view|open|cat", re.IGNORECASE)),
)
TARGET_KEYS = (
    "command",
    "commandline",
    "cmd",
    "path",
    "file_path",
    "filepath",
    "absolutepath",
    "directorypath",
    "pattern",
    "query",
)
SHELL_RE = re.compile(r"^\S*/(?:zsh|bash|sh) -l?c (?:(['\"])(.*?)\1?|(.*))$", re.DOTALL)
BUILT_IN_RE = re.compile(r"[A-Z][A-Za-z]+\Z")
EXEC_LINE_RE = re.compile(r"^(.+?)(?: in /.*)?$")


class Activity(NamedTuple):
    kind: str
    target: str
    calls: tuple[str, ...]


THINKING = Activity("think", "", ())
REPLYING = Activity("reply", "", ())


def _target(params: Any) -> str:
    lowered = {str(k).lower(): v for k, v in params.items()} if isinstance(params, dict) else {}
    found = next((v for k in TARGET_KEYS if isinstance(v := lowered.get(k), str) and v.strip()), "")
    # Batch tools hold a list of requests. The first one is enough to say what is going on.
    batches = (v[0] for v in lowered.values() if isinstance(v, list) and v and isinstance(v[0], dict))
    return found or next(filter(None, map(_target, batches)), "")


def _tool(name: str, params: Any, *calls: Any) -> Activity:
    kind = next((k for k, pattern in KINDS if pattern.search(name)), "tool")
    target = _target(params)
    if kind == "run" and (shell := SHELL_RE.match(target)):
        target = shell.group(2) or shell.group(3) or ""
    elif kind in ("read", "edit"):
        target = target.rstrip("/").rsplit("/", 1)[-1]
    elif kind == "tool":
        target = target or name
    return Activity(kind, redaction.display(target, MAX_TARGET_CHARS), tuple(map(str, calls)))


def _claude(ev: dict[str, Any]) -> Activity | None:
    blocks = ev["message"]["content"] if ev.get("type") == "assistant" else []
    if not blocks:
        return None
    calls = [b for b in blocks if b["type"] == "tool_use"]
    if calls:
        return _tool(calls[-1]["name"], calls[-1].get("input"), *(c.get("id") for c in calls))
    return {"text": REPLYING, "thinking": THINKING}.get(blocks[-1]["type"])


def _kimi(ev: dict[str, Any]) -> Activity | None:
    if ev.get("role") != "assistant":
        return None
    calls = ev.get("tool_calls")
    if not calls:
        return REPLYING
    last = calls[-1]["function"]
    return _tool(last["name"], json.loads(last.get("arguments") or "{}"), *(c.get("id") for c in calls))


def _opencode(ev: dict[str, Any]) -> Activity | None:
    if ev.get("type") == "tool_use":
        part = ev["part"]
        return _tool(part["tool"], (part.get("state") or {}).get("input"), part.get("callID") or part.get("id"))
    return REPLYING if ev.get("type") == "text" else None


def _agy(ev: dict[str, Any]) -> Activity | None:
    step = ev.get("step_update") or {}
    if step.get("step_type") == "tool":
        return _tool(step["tool_name"], (step.get("tool_info") or {}).get("parameters"), step.get("step_index"))
    return REPLYING if step.get("step_type") == "agent_response" else None


def _mcode(ev: dict[str, Any]) -> Activity | None:
    item = ev.get("item") or {}
    if item.get("type") == "tool_call":
        return _tool(item["toolCall"]["name"], item["toolCall"].get("input"), item.get("id"))
    return {"agent_message": REPLYING, "reasoning": THINKING}.get(item.get("type"))


JSON_READERS: dict[str, Callable[[dict[str, Any]], Activity | None]] = {
    "claude": _claude,
    "codebuddy": _claude,
    "kimi": _kimi,
    "opencode": _opencode,
    "agy": _agy,
    "mcode": _mcode,
}


class Reader:
    """Call `report` once per line: an Activity when the line names one, else None as a sign of life."""

    def __init__(self, cli: str, report: Callable[[Activity | None], None]):
        self.cli = cli
        self.report = report
        self.lines = {name: stream_filters.Lines(MAX_LINE_BYTES) for name in ("stdout", "stderr")}
        self.heading = ""
        self.commands = 0

    def feed(self, stream: str, chunk: bytes) -> None:
        for raw in self.lines[stream].feed(chunk):
            line = raw.decode("utf-8", errors="replace")
            if self.cli in EXEC_CLIS:
                self.report(self._exec(line) if stream == "stderr" else None)
            else:
                self.report(self._json(line) if stream == "stdout" else None)

    def _json(self, line: str) -> Activity | None:
        try:
            event = json.loads(line)
            return JSON_READERS[self.cli](event) if isinstance(event, dict) else None
        # A changed stream format only costs the display. The review itself has its own parser.
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
            return None

    def _exec(self, line: str) -> Activity | None:
        """Codex and TRAE CLI log a bare heading to stderr, then its content on the next lines."""
        heading, self.heading = self.heading, line.strip()
        if heading == "exec" and (command := EXEC_LINE_RE.match(line.strip())):
            self.commands += 1
            # TRAE CLI logs its built-in tools here by name alone, such as `Read in /`.
            if BUILT_IN_RE.match(command.group(1)):
                return _tool(command.group(1), None, self.commands)
            return _tool("exec", {"command": command.group(1)}, self.commands)
        return {"codex": REPLYING, "thinking": THINKING}.get(self.heading)
