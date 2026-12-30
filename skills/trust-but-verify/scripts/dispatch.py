"""Parallel Batch execution, job-local cancellation and durable review progress."""

from __future__ import annotations

import concurrent.futures
import contextlib
import fcntl
import hashlib
import json
import os
import stat
import time
from functools import partial
from pathlib import Path
from typing import Any, Callable

import activity
import adapters
import agent_progress
import models
import process_exec as pexec
import progress
import registry
import safe_io

HEARTBEAT_SEC = 60
MAX_WORKERS = 6
CHECKPOINT = ".review-results.json"
MAX_HISTORY = 10


@contextlib.contextmanager
def exclusive(work: Path):
    # A second runner must not consume the same streams or remove a live review.
    fd = os.open(work, safe_io.DIR_OPEN_FLAGS)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("work directory already in use") from exc
        yield
    finally:
        os.close(fd)


def _channel(work: Path, job: str) -> Path:
    return work / f".cancel-{job}.fifo"


def cancel(work: Path, job: str) -> None:
    # Only the worker owning the child process group can terminate it.
    path = _channel(work, job)
    if work.is_symlink() or not path.is_fifo() or path.is_symlink():
        raise ValueError("no live Batch with this ID")
    fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | safe_io.NOFOLLOW_FLAG)
    try:
        if not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError("invalid cancellation channel")
        os.write(fd, b"1")
    finally:
        os.close(fd)


@contextlib.contextmanager
def _listening(req: adapters.AdapterRequest):
    path = _channel(req.work_dir, req.job_id)
    if path.is_fifo() and not path.is_symlink():
        path.unlink()
    os.mkfifo(path, 0o600)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | safe_io.NOFOLLOW_FLAG)
        try:
            yield fd
        finally:
            os.close(fd)
    finally:
        path.unlink(missing_ok=True)


def _worker(req, cfg, defaults, catalog, fd, tracker):
    cli = registry.canonical_cli(req.cli, cfg)
    started = time.monotonic()
    token = pexec.cancel_fd.set(fd)
    observer = progress.observer.set(partial(tracker.update, req.job_id))
    sink = progress.output_sink.set(activity.Reader(cli, partial(tracker.output, req.job_id)).feed)
    try:
        pexec.check_cancelled()
        return adapters.run_adapter(req, cfg, local_defaults=defaults.get(cli), catalog=catalog)
    except pexec.Cancelled:
        return adapters.build_job_result(
            req,
            cli=cli,
            status="cancelled",
            exit_code=130,
            duration_sec=round(time.monotonic() - started, 1),
            anomalies=["cancelled by user"],
        )
    # Isolate unexpected adapter failures from the other Batches.
    except Exception as exc:  # noqa: BLE001
        return adapters.build_job_result(
            req, cli=cli, duration_sec=round(time.monotonic() - started, 1), anomalies=[f"execution error: {exc}"]
        )
    finally:
        progress.observer.reset(observer)
        progress.output_sink.reset(sink)
        pexec.cancel_fd.reset(token)


def _catalog(requests, cfg, defaults):
    names = []
    for req in requests:
        cli, model, _ = registry.resolve_cli_and_model(req.cli, req.model, cfg)
        if cli == "opencode":
            names.append(model or defaults[cli][0])
    binary = registry.resolve_binary("opencode", cfg) if names else None
    if binary:
        return models.catalog(binary, names, defaults["opencode"][2] or {})
    return None


def _complete(result: dict[str, Any], lens: str) -> bool:
    return result["lens_coverage"][lens] == "complete" and result["status"] in (
        "success",
        "incomplete",
        "timeout_partial",
    )


def coverage(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    # Keep completed Batch IDs for grounding, but a model must cover every assigned security boundary.
    security_parts = [
        r for r in results if r.get("whole_repo") and r["cli"] == "traecli" and "security" in r["lens_coverage"]
    ]
    gaps = {r["model"] for r in security_parts if not _complete(r, "security")}
    summaries = {}
    for result in results:
        if result.get("follow_up"):
            continue
        for lens in result["lens_coverage"]:
            row = summaries.setdefault(lens, {"assigned": [], "complete": [], "models": [], "unidentified": []})
            row["assigned"].append(result["id"])
            if not _complete(result, lens):
                continue
            row["complete"].append(result["id"])
            model = result["model"]
            if model == "CLI default":
                row["unidentified"].append(result["id"])
                continue
            if lens == "security" and result in security_parts and (model in gaps or "CLI default" in gaps):
                continue
            if model not in row["models"]:
                row["models"].append(model)
    for row in summaries.values():
        row["count"] = len(row["models"])
        row["single_model"] = row["count"] == 1
    return summaries


def _fingerprint(req: adapters.AdapterRequest) -> str:
    # A timeout changes how long we wait, not which review the evidence belongs to.
    inputs = {**vars(req), "timeout_sec": None}
    # Omitted optional fields keep the fingerprints of retained runs.
    for key in ("model_source", "whole_repo"):
        if not inputs.get(key):
            inputs.pop(key, None)
    digest = hashlib.sha256(json.dumps(inputs, default=str, sort_keys=True).encode())
    for path in (req.brief_path, req.diff_path):
        if path:
            with path.open("rb") as fh:
                for block in iter(lambda: fh.read(65536), b""):
                    digest.update(block)
    return digest.hexdigest()


def _load(work, digest, requests, only):
    if not only:
        return {}
    jobs = {r.job_id: r for r in requests}
    unknown = only.difference(jobs)
    if unknown:
        raise ValueError(f"unknown Batch ID: {', '.join(sorted(unknown))}")
    path = work / CHECKPOINT
    if path.is_symlink() or not path.is_file():
        raise ValueError("--only requires a retained run in this work directory")
    previous = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(previous, dict)
        or previous.get("clean") is not True
        or previous.get("jobs") != list(jobs)
        or previous.get("digest") != digest
        or not isinstance(previous.get("results"), list)
    ):
        raise ValueError("invalid or outdated results checkpoint")
    ordered = {}
    for row in previous["results"]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in jobs:
            raise ValueError("checkpoint does not match jobs")
        job = row["id"]
        req = jobs[job]
        if row.get("input_digest") != _fingerprint(req):
            raise ValueError(f"Batch {job} changed since previous run. Only timeout_sec may change on a retry")
        if (
            job in ordered
            or row.get("lenses") != req.lenses
            or not isinstance(row.get("attempts", []), list)
            or not isinstance(row.get("lens_coverage"), dict)
            or set(row["lens_coverage"]) != set(req.lenses)
            or not all(isinstance(row.get(key), str) for key in ("status", "cli", "model"))
        ):
            raise ValueError(f"invalid checkpoint entry for {job}")
        ordered[job] = row
    if ordered.keys() != jobs.keys():
        raise ValueError("incomplete results checkpoint")
    return ordered


def save_checkpoint(work: Path, digest: str, requests, results, *, clean: bool | None):
    state = {"digest": digest, "clean": clean, "jobs": [r.job_id for r in requests], "results": results}
    safe_io.write_safe_text(work / CHECKPOINT, json.dumps(state, ensure_ascii=False), root_dir=work)


def _progress(req, results, out_path):
    interim = {
        "repo_root": str(req.repo_root),
        "work_dir": str(req.work_dir),
        "cleaned_up": False,
        "workdir_retained_reason": "running",
        "baseline": {"clean": None},
        "results": results,
        "coverage": coverage(results),
    }
    safe_io.write_safe_text(out_path, json.dumps(interim, ensure_ascii=False))


def execute(requests, cfg, defaults, only, digest, out_path: Path | None, log: Callable[[str], None]):
    work = requests[0].work_dir
    ids = [name.strip() for name in only.split(",")] if only is not None else []
    targets = set(ids)
    if "" in targets or len(ids) != len(targets):
        raise ValueError("--only requires distinct, non-empty Batch IDs")
    ordered = _load(work, digest, requests, targets)
    selected = [r for r in requests if not targets or r.job_id in targets]
    fingerprints = {r.job_id: _fingerprint(r) for r in selected}
    prior = {name: ordered.pop(name) for name in targets}
    reruns = {name: len(row.get("attempts", [])) + 1 for name, row in prior.items()}
    started = time.monotonic()
    with contextlib.ExitStack() as stack:
        clis = {r.job_id: registry.canonical_cli(r.cli, cfg) for r in selected}
        board = agent_progress.Board(selected, clis, reruns, log)
        tracker = stack.enter_context(progress.Progress(work, selected, log, board))
        channels = {r.job_id: stack.enter_context(_listening(r)) for r in selected}
        catalog = _catalog(selected, cfg, defaults)
        pool = stack.enter_context(concurrent.futures.ThreadPoolExecutor(max_workers=min(len(selected), MAX_WORKERS)))
        pending = {pool.submit(_worker, r, cfg, defaults, catalog, channels[r.job_id], tracker): r for r in selected}
        while pending:
            done, _ = concurrent.futures.wait(
                pending, timeout=HEARTBEAT_SEC, return_when=concurrent.futures.FIRST_COMPLETED
            )
            if not done:
                log(
                    f"still waiting on {', '.join(r.job_id for r in pending.values())} ({int(time.monotonic() - started)}s elapsed)"
                )
            for future in done:
                req = pending.pop(future)
                result = future.result()
                _channel(work, req.job_id).unlink(missing_ok=True)
                result["input_digest"] = fingerprints[req.job_id]
                previous = prior.get(req.job_id)
                if previous:
                    attempts = previous.pop("attempts", [])
                    result["attempts"] = (attempts + [previous])[-MAX_HISTORY:]
                ordered[req.job_id] = result
                log(f"{req.job_id} finished: status={result['status']} ({result['duration_sec']}s)")
                results = [ordered[r.job_id] for r in requests if r.job_id in ordered]
                save_checkpoint(work, digest, requests, results, clean=None)
                if out_path:
                    _progress(req, results, out_path)
                tracker.update(req.job_id, result["status"], result)
    return results
