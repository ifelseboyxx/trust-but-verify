"""Agent Progress v1: one shared file per dispatch that any status display on this machine can read."""

from __future__ import annotations

import json
import os
import re
import stat
import time
from pathlib import Path
from typing import Any, Callable

import process_exec
import redaction
import safe_io

VERSION = 1
KEEP_SEC = 24 * 3600
MAX_TITLE_CHARS = 200
MAX_REASON_CHARS = 120
FILE_NAME_RE = re.compile(r"\d{13}-\d+\.json\Z")
LEFTOVER_RE = re.compile(r"\.\d{13}-\d+\.json\.\d+\.[0-9a-f]+\.tmp\Z")
NAMES = {
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "agy": "Gemini",
    "grok": "Grok",
    "kimi": "Kimi",
    "codebuddy": "CodeBuddy",
    "traecli": "TRAE",
    "mcode": "MiniMax",
}
# Only IDs confirmed to equal the one the host's status line knows: a wrong ID would hide the run there.
SESSION_ENV = {
    "claude": "CLAUDE_CODE_SESSION_ID",
    "codex": "CODEX_THREAD_ID",
    "agy": "ANTIGRAVITY_CONVERSATION_ID",
    "kimi": "KIMI_CODE_SESSION_ID",
    "traecli": "TRAECLI_THREAD_ID",
}
# An incomplete report was delivered but lost a Lens, and the format has no state of its own for that.
END_STATES = {s: s for s in ("success", "failed", "timeout", "timeout_partial", "cancelled")} | {"incomplete": "failed"}


def folder() -> Path:
    if explicit := os.environ.get("AGENT_PROGRESS_DIR", "").strip():
        return Path(explicit).expanduser()
    state_home = os.environ.get("XDG_STATE_HOME", "").strip() or "~/.local/state"
    return Path(state_home).expanduser() / "agent-progress"


def _host() -> str:
    found = [cli for cli, markers in process_exec.HOST_MARKERS.items() if any(map(os.environ.get, markers))]
    # A Host started from another Host's shell inherits its variables, and nothing here tells which one is inside.
    return found[0] if len(found) == 1 else ""


def _reason(state: str, result: dict[str, Any]) -> str:
    if state in ("success", "cancelled"):
        return ""
    if result.get("status") == "incomplete" and result.get("missing_lenses"):
        return redaction.display(f"report lacks {', '.join(result['missing_lenses'])}", MAX_REASON_CHARS)
    return redaction.display(str((result.get("anomalies") or [""])[0]), MAX_REASON_CHARS)


class Board:
    """No error in here may reach the review: the first one turns the shared file off."""

    def __init__(self, requests, clis: dict[str, str], reruns: dict[str, int], log: Callable[[str], None]):
        self.log = log
        self.path: Path | None = None
        self.jobs: dict[str, dict[str, Any]] = {}
        self._calls: dict[str, set[str]] = {r.job_id: set() for r in requests}
        self._guard(self._open, requests, clis, reruns)

    def _guard(self, action: Callable[..., None], *args: Any) -> None:
        try:
            action(*args)
        except Exception as exc:  # noqa: BLE001
            self.path = None
            self.log(f"shared progress stopped: {exc}. The review continues")

    def _open(self, requests, clis: dict[str, str], reruns: dict[str, int]) -> None:
        now = time.time()
        home = folder()
        # A review of a home directory or dotfiles repository may contain the state folder itself.
        if safe_io.is_within(home, requests[0].repo_root):
            self.log("shared progress is off: its folder is inside the reviewed repository")
            return
        for req in requests:
            title = redaction.display(req.title or ", ".join(req.lenses), MAX_TITLE_CHARS)
            count = reruns.get(req.job_id, 0)
            cli = clis[req.job_id]
            self.jobs[req.job_id] = {
                "id": req.job_id,
                "agent": cli,
                "name": NAMES.get(cli, cli),
                "title": f"{title} (rerun {count})" if count else title,
                "state": "queued",
                "started_at": now,
                "last_at": now,
                "ended_at": None,
                "action": None,
                "steps": 0,
                "reason": "",
            }
        caller = _host()
        self.data = {
            "version": VERSION,
            "source": "trust-but-verify",
            "pid": os.getpid(),
            "caller": caller,
            "session_id": os.environ.get(SESSION_ENV.get(caller, ""), ""),
            "cwd": os.getcwd(),
            "started_at": now,
            "closed_at": None,
            "jobs": list(self.jobs.values()),
        }
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._prune(home, now)
        self.path = home / f"{int(now * 1000)}-{os.getpid()}.json"
        self._write()

    def _prune(self, home: Path, now: float) -> None:
        for old in home.iterdir():
            # The user can point this at any folder, so only names in this format are ours to delete.
            if FILE_NAME_RE.match(old.name) or LEFTOVER_RE.match(old.name):
                info = old.lstat()
                if stat.S_ISREG(info.st_mode) and now - info.st_mtime > KEEP_SEC:
                    old.unlink(missing_ok=True)

    def _write(self) -> None:
        safe_io.write_safe_bytes(self.path, json.dumps(self.data, ensure_ascii=False).encode())

    def flush(self) -> None:
        if self.path:
            self._guard(self._write)

    def output(self, job_id: str, found) -> None:
        if not self.path:
            return
        job = self.jobs[job_id]
        job["last_at"] = time.time()
        if found:
            job["action"] = {"kind": found.kind, "target": found.target}
            self._calls[job_id].update(found.calls)
            job["steps"] = len(self._calls[job_id])

    def update(self, job_id: str, event: str, result: dict[str, Any] | None = None) -> None:
        if not self.path:
            return
        job, now = self.jobs[job_id], time.time()
        if result is not None:
            state = END_STATES.get(event, "failed")
            job.update(state=state, last_at=now, ended_at=now, reason=_reason(state, result))
        else:
            # Retries and salvage rounds are the same job still running.
            job.update(state="running", last_at=now, started_at=now if job["state"] == "queued" else job["started_at"])
        self.flush()

    def close(self) -> None:
        if not self.path:
            return
        now = time.time()
        for job in self.jobs.values():
            if job["ended_at"] is None:
                job.update(state="cancelled", ended_at=now)
        self.data["closed_at"] = now
        self.flush()
