"""Small, read-only status snapshots for Hosts waiting on background reviews."""

from __future__ import annotations

import fcntl
import json
import math
import os
import stat
import threading
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable

import safe_io

FILENAME = ".review-progress.json"
MAX_BYTES = 64 * 1024
MAX_WAIT_SEC = 60
POLL_SEC = 0.5
ACTIVE = {"queued", "running", "retrying", "salvaging"}
TICK_SEC = 1.0
observer: ContextVar[Callable[..., None] | None] = ContextVar("review_progress", default=None)


def notify(event: str, **fields: Any) -> None:
    callback = observer.get()
    if event and callback:
        callback(event, **fields)


output_sink: ContextVar[Callable[[str, bytes], None] | None] = ContextVar("review_output", default=None)


def output(stream: str, chunk: bytes) -> None:
    if sink := output_sink.get():
        sink(stream, chunk)


class Progress:
    """Status snapshot for the waiting Host, plus the optional shared board. Use as a context manager for live output."""

    def __init__(self, work: Path, selected, log: Callable[[str], None], board=None):
        self.board = board
        self.calls: dict[str, set[str]] = {r.job_id: set() for r in selected}
        self.touched = False
        self.closed = threading.Event()
        self.ticker = threading.Thread(target=self._tick, daemon=True)
        self.work = work
        self.log = log
        self.lock = threading.Lock()
        self.started_at = time.monotonic()
        self.disabled = False
        self.rows = {
            r.job_id: {"id": r.job_id, "cli": r.cli, "lenses": r.lenses, "status": "queued", "started": False}
            for r in selected
        }
        self.revision = str(time.time_ns())
        self._save()

    def _save(self) -> None:
        payload = {"revision": self.revision, "started_at": self.started_at, "batches": list(self.rows.values())}
        if all(row["status"] not in ACTIVE for row in self.rows.values()):
            payload["finished_at"] = time.monotonic()
        encoded = json.dumps(payload, ensure_ascii=False).encode()
        if len(encoded) > MAX_BYTES:
            raise ValueError("progress snapshot too large")
        safe_io.write_safe_bytes(self.work / FILENAME, encoded, root_dir=self.work)

    def __enter__(self):
        self.ticker.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.closed.set()
        self.ticker.join()
        if self.board:
            self.board.close()

    def _tick(self) -> None:
        # Output arrives many times a second. One write per second is enough for a person to follow.
        while not self.closed.wait(TICK_SEC):
            with self.lock:
                if self.touched:
                    self.touched = False
                    self._save_or_stop()
                    if self.board:
                        self.board.flush()

    def output(self, job: str, found) -> None:
        with self.lock:
            row = self.rows[job]
            row["last_output"] = time.monotonic()
            if found:
                row["activity"] = {"kind": found.kind, "target": found.target}
                self.calls[job].update(found.calls)
                row["tool_calls"] = len(self.calls[job])
            if self.board:
                self.board.output(job, found)
            self.touched = True

    def _save_or_stop(self) -> None:
        # A monitoring write failure must not terminate a live Reviewer subprocess.
        if self.disabled:
            return
        try:
            self._save()
        except (ValueError, OSError) as exc:
            self.disabled = True
            self.log(f"progress updates stopped: {exc}. Check the run output")

    def update(self, job: str, event: str, result: dict[str, Any] | None = None, **fields: Any) -> None:
        with self.lock:
            row = self.rows[job]
            if event == "settings":
                row.update(fields)
                return
            if event == "step":
                # Step counts are useful on a heartbeat but should not wake the Host on each tool call.
                row["steps"] = row.get("steps", 0) + 1
            else:
                self.revision = str(time.time_ns())
                row["status"] = event
                if self.board:
                    self.board.update(job, event, result)
                if result is None:
                    row["started"] = True
                    row["last_output"] = time.monotonic()
                    self.log(f"{job} {'started' if event == 'running' else event}")
                else:
                    for key in ("duration_sec", "lens_coverage", "model", "effort", "output_issue"):
                        if key in result:
                            row[key] = result[key]
                    if result["status"] == "failed" and result["anomalies"]:
                        row["error"] = result["anomalies"][0][:240]
            self._save_or_stop()


def _read(work: Path) -> dict[str, Any]:
    directory = os.open(work, safe_io.DIR_OPEN_FLAGS)
    try:
        fd = os.open(FILENAME, os.O_RDONLY | os.O_NONBLOCK | safe_io.NOFOLLOW_FLAG, dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                raise ValueError("invalid progress file")
            snapshot = json.loads(os.read(fd, MAX_BYTES))
        finally:
            os.close(fd)
        rows = snapshot.get("batches") if isinstance(snapshot, dict) else None
        if (
            not isinstance(rows, list)
            or not rows
            or not all(
                isinstance(r, dict)
                and isinstance(r.get("status"), str)
                and isinstance(r.get("started"), bool)
                and isinstance(r.get("id"), str)
                for r in rows
            )
        ):
            raise ValueError("invalid progress snapshot")
        start = snapshot.get("started_at")
        end = snapshot.get("finished_at", time.monotonic())
        if not isinstance(snapshot.get("revision"), str) or not all(
            isinstance(t, float) and math.isfinite(t) and t >= 0 for t in (start, end)
        ):
            raise ValueError("invalid progress metadata")
        pending = any(r["status"] in ACTIVE for r in rows)
        state = "finished"
        if pending:
            # A crashed runner can leave its last snapshot behind. Its directory lock dies with it.
            try:
                fcntl.flock(directory, fcntl.LOCK_SH | fcntl.LOCK_NB)
                state = "interrupted"
            except BlockingIOError:
                state = "running"
    finally:
        os.close(directory)
    for row in rows:
        seen = row.pop("last_output", None)
        if state == "running" and row["status"] in ACTIVE and type(seen) is float and math.isfinite(seen):
            row["idle_sec"] = max(0, int(end - seen))
    return {
        "state": state,
        "revision": snapshot["revision"],
        "elapsed_sec": max(0, int(end - start)),
        "batches": rows,
    }


def status(work: Path, wait: int, since: str) -> dict[str, Any]:
    if not 0 <= wait <= MAX_WAIT_SEC:
        raise ValueError(f"--wait must be between 0 and {MAX_WAIT_SEC} seconds")
    deadline = time.monotonic() + wait
    while True:
        try:
            current = _read(work)
        except FileNotFoundError:
            if time.monotonic() >= deadline:
                raise ValueError("no progress snapshot yet. Check the run command and work directory") from None
        else:
            ready = all(r["status"] != "queued" for r in current["batches"]) or any(
                r["status"] == "failed" for r in current["batches"]
            )
            changed = current["revision"] != since if since else ready
            if changed or current["state"] != "running" or time.monotonic() >= deadline:
                return current
        time.sleep(min(POLL_SEC, max(0, deadline - time.monotonic())))
