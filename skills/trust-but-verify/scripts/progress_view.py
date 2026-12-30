"""`watch`: draw the shared progress files of this project in any terminal."""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import agent_progress
import redaction
import safe_io

QUIET_SEC = 90
STUCK_SEC = 300
LINGER_SEC = 30
LOST_LINGER_SEC = 600
REFRESH_SEC = 1.0
DEFAULT_COLUMNS = 80
MAX_FILES = 256
MAX_BYTES = 128 * 1024
MAX_PID = 2**31 - 1
MAX_SECONDS = 1e11
SPINNER = "◐◓◑◒"
VERBS = {"read": "read", "search": "search", "edit": "edit", "run": "run", "tool": "use", "think": "thinking"}
VERBS["reply"] = "replying"
ACTIVE = ("queued", "running")
ENDINGS = {
    "success": ("●", "done"),
    "failed": ("×", "failed"),
    "timeout": ("×", "timed out"),
    "timeout_partial": ("×", "timed out with a partial report"),
    "cancelled": ("–", "cancelled"),
    "interrupted": ("×", "interrupted"),
}


def _seconds(value: Any) -> float:
    if type(value) not in (int, float) or not 0 <= value <= MAX_SECONDS:
        raise ValueError("invalid time")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError("invalid text")
    return redaction.one_line(value)


def _job(raw: dict[str, Any]) -> dict[str, Any]:
    state, action, steps = raw["state"], raw["action"], raw["steps"]
    if state not in ACTIVE and (state not in ENDINGS or state == "interrupted"):
        raise ValueError("invalid state")
    if type(steps) is not int or steps < 0 or (raw["ended_at"] is None) != (state in ACTIVE):
        raise ValueError("invalid job")
    doing = ""
    if action is not None:
        doing = f"{VERBS[action['kind']]} {_text(action['target'])}".strip()
    return {
        "name": _text(raw["name"]),
        "title": _text(raw["title"]),
        "reason": _text(raw["reason"]),
        "state": state,
        "steps": steps,
        "doing": doing,
        "started_at": _seconds(raw["started_at"]),
        "last_at": _seconds(raw["last_at"]),
        "ended_at": None if raw["ended_at"] is None else _seconds(raw["ended_at"]),
    }


def _read(path: Path) -> dict[str, Any]:
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | safe_io.NOFOLLOW_FLAG)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("invalid file")
        return json.loads(os.read(fd, MAX_BYTES))
    finally:
        os.close(fd)


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _jobs(raw: dict[str, Any], here: Path, now: float) -> list[dict[str, Any]]:
    pid, cwd = raw["pid"], raw["cwd"]
    if type(raw["version"]) is not int or raw["version"] != agent_progress.VERSION:
        raise ValueError("unknown version")
    if type(pid) is not int or not 0 < pid <= MAX_PID or not os.path.isabs(cwd):
        raise ValueError("invalid run")
    there = Path(os.path.realpath(cwd))
    if not (safe_io.is_within(here, there) or safe_io.is_within(there, here)):
        return []
    caller = _text(raw["caller"])
    host = agent_progress.NAMES.get(caller, caller)
    jobs = [{**_job(job), "host": host} for job in raw["jobs"]]
    if raw["closed_at"] is not None:
        return jobs if now - _seconds(raw["closed_at"]) < LINGER_SEC else []
    if jobs and not _is_alive(pid):
        if now - max(job["last_at"] for job in jobs) >= LOST_LINGER_SEC:
            return []
        for job in jobs:
            if job["ended_at"] is None:
                job.update(state="interrupted", ended_at=job["last_at"], reason="")
    return jobs


def load(now: float) -> list[dict[str, Any]]:
    here = Path.cwd().resolve()
    try:
        names = sorted(n for n in os.listdir(agent_progress.folder()) if agent_progress.FILE_NAME_RE.match(n))
    except OSError:
        return []
    jobs = []
    for name in names[-MAX_FILES:]:
        try:
            jobs += _jobs(_read(agent_progress.folder() / name), here, now)
        # Any process may write here, so one bad field skips the whole file.
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return jobs


def _ago(seconds: float) -> str:
    minutes, secs = divmod(max(0, int(seconds)), 60)
    return f"{minutes}m{secs}s" if minutes else f"{secs}s"


def _row(job: dict[str, Any], now: float) -> str:
    minutes, secs = divmod(max(0, int((job["ended_at"] or now) - job["started_at"])), 60)
    silence = now - job["last_at"]
    if job["ended_at"] is not None:
        icon, text = ENDINGS[job["state"]]
        details = [f"{text}: {job['reason']}" if job["reason"] else text]
    elif job["state"] == "queued":
        icon, details = "○", ["queued"]
    else:
        icon = "!" if silence >= STUCK_SEC else "◌" if silence >= QUIET_SEC else SPINNER[int(now) % len(SPINNER)]
        word = f"no activity {_ago(silence)}" if silence >= STUCK_SEC else f"quiet {_ago(silence)}"
        steps = f"{job['steps']} step{'s' if job['steps'] != 1 else ''}" if job["steps"] else ""
        details = [job["doing"], steps, word if silence >= QUIET_SEC else f"{_ago(silence)} ago"]
    details.append(f"from {job['host']}" if job["host"] else "")
    return f"{icon} {job['name']} {job['title']} {minutes:02d}:{secs:02d}\n  " + " · ".join(filter(None, details))


def render(jobs: list[dict[str, Any]], now: float) -> str:
    return "\n".join(_row(job, now) for job in jobs)


def _width(ch: str) -> int:
    return 0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def columns(text: str) -> int:
    return sum(map(_width, text))


def _cut(line: str, width: int) -> str:
    if columns(line) <= width:
        return line
    kept, used = "", 1
    for ch in line:
        used += _width(ch)
        if used > width:
            break
        kept += ch
    return kept + "…"


def fit(text: str, width: int) -> str:
    return "\n".join(_cut(line, width) for line in text.splitlines())


def watch() -> int:
    is_live = sys.stdout.isatty()
    try:
        while True:
            now = time.time()
            text = render(load(now), now) or "No reviews running in this project. New ones appear here. Ctrl-C to quit"
            # Some terminals report a width of 0, which Python before 3.11 returns as is.
            frame = fit(text, shutil.get_terminal_size().columns or DEFAULT_COLUMNS)
            print(("\033[H\033[2J" if is_live else "") + frame, flush=True)
            if not is_live:
                return 0
            time.sleep(REFRESH_SEC)
    except KeyboardInterrupt:
        return 0
