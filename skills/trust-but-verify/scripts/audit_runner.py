#!/usr/bin/env python3
"""Deterministic orchestrator for trust-but-verify read-only multi-CLI lens reviews.

Subcommands:
  probe   --cli codex,claude,opencode,agy,grok,kimi,codebuddy,traecli,mcode [--offline]
  prepare --repo <path> [--diff HEAD|BRANCH|<range>] [--paths p1,p2] [--keep-build] [--work-dir <dir>]
  run     --repo <path> --jobs <jobs.json> --work-dir <dir> [--keep-workdir] [--out <json>] [--only <id>[,<id>...]]
  status  --work-dir <dir> [--wait <seconds>] [--since <revision>]
  watch
  cancel  --work-dir <dir> --only <id>
  verify  --repo <path> --work-dir <dir> [--keep-workdir]
  cleanup --work-dir <dir>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# Disable bytecode writes before importing sibling modules (zero-write when auditing own repo).
sys.dont_write_bytecode = True

# Ensure sibling modules resolve even when invoked via symlink or any CWD.
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import adapters
import dispatch
import grok_adapter
import models
import process_exec as pexec
import progress
import progress_view
import registry
import session_store
import user_config
import workspace

ALL_CLIS = tuple(registry.PROFILES.keys())
TOOL_NAME = session_store.TOOL_NAME
TEMP_DIR_PREFIX = session_store.TEMP_DIR_PREFIX
OWNER_MARKER = session_store.OWNER_MARKER
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_JOBS = 12
MAX_JOBS_FILE_BYTES = 256 * 1024

# Backwards-compatible internal alias used by unit tests.
_write_owner_marker = session_store.write_owner_marker


def _log(msg: str) -> None:
    print(f"[{TOOL_NAME}] {pexec.sanitize_log_text(msg)}", file=sys.stderr, flush=True)


def _emit_json(payload: dict[str, Any], out_path: Path | None = None) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        session_store.write_safe_text(out_path, serialized)
    print(serialized)


def cmd_probe(args: argparse.Namespace) -> int:
    cfg = user_config.load_user_config(Path(args.config) if getattr(args, "config", "") else None)
    raw = [c.strip() for c in args.cli.split(",") if c.strip()] if args.cli else list(ALL_CLIS)
    items = {}
    reviewers = {}
    for item in raw:
        cli, model, source = registry.resolve_cli_and_model(item, "", cfg)
        discover = cli not in registry.PROFILES
        if discover:
            cli = "opencode"
        if cli not in items:
            info = registry.probe_local_cli(cli, offline=args.offline, cfg=cfg)
            binary = info.get("binary")
            if cli in ("codex", "traecli") and binary:
                info["sandbox_mode"], info["nested_sandbox_blocked"] = pexec.probe_exec_sandbox(cli, str(binary))
            if cli == "grok" and binary:
                info.update(grok_adapter.probe(str(binary)))
            items[cli] = info
        info = items[cli]
        if discover:
            selection = models.resolve_name(item, info)
            if selection["status"] != "resolved":
                reviewers[item] = selection
                continue
            model, source = selection["model"], selection["model_source"]
        effective = model or info.get("local_config_model", "")
        timeout, timeout_source = registry.resolve_timeout(cli, effective, 1, cfg, None)
        reviewers[item] = {
            "recommended_timeout_sec": timeout,
            "timeout_source": timeout_source,
            "status": "resolved",
            "cli": cli,
            "model": model,
            "model_source": source or ("local config" if effective else "CLI default"),
            "lens_budget": registry.lens_budget_for(cli, effective, cfg),
        }
        if cli == "traecli":
            timeout, timeout_source = registry.resolve_timeout(cli, effective, 1, cfg, None, whole_repo=True)
            reviewers[item]["whole_repo"] = {
                "lens_budget": registry.lens_budget_for(cli, effective, cfg, whole_repo=True),
                "recommended_timeout_sec": timeout,
                "timeout_source": timeout_source,
            }
            effort, origin = adapters.trae_whole_repo_effort(
                effective, info.get("local_config_effort", ""), *registry.resolve_effort(cli, cfg=cfg)
            )
            if origin == "whole_repo":
                reviewers[item]["whole_repo"].update(effort=effort, effort_source=origin)
    if args.cli:
        for info in items.values():
            info.pop("available_models", None)
    config = cfg if cfg.get("loaded") or cfg.get("error") else {"loaded": False}
    _emit_json({"clis": items, "reviewers": reviewers, "user_config": config})
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo).expanduser().resolve()
    if not repo_root.is_dir():
        _log(f"repository directory does not exist: {repo_root}")
        return 1

    try:
        work_dir, created = session_store.create_work_dir(repo_root, args.work_dir or None)
    except (OSError, ValueError) as err:
        _log(f"failed to create temp work_dir: {err}")
        return 1

    try:
        baseline = workspace.capture_baseline(repo_root)
        if baseline.get("capture_error"):
            if created:
                session_store.safe_remove_work_dir(work_dir, expected_repo_root=repo_root)
            dirty = session_store.dirty_baseline_result(
                f"DIRTY (baseline capture failed; cannot verify zero-write: {baseline['capture_error']})"
            )
            _emit_json({"repo_root": str(repo_root), "baseline": dirty})
            return 3
        baseline_path = session_store.save_baseline(work_dir, repo_root, baseline)

        diff_meta: dict[str, Any] | None = None
        if args.diff:
            diff_spec = args.diff
            if diff_spec == "BRANCH":
                base_branch = workspace.detect_default_branch(repo_root)
                diff_spec = f"{base_branch}...HEAD"
            pathspecs = [p for raw in args.paths for p in raw.split(",")] if args.paths else None
            diff_meta = workspace.generate_diff_patch(
                repo_root,
                work_dir / "diff.patch",
                diff_spec=diff_spec,
                keep_build=args.keep_build,
                max_file_lines=args.max_file_lines,
                paths=pathspecs,
            )
    except (OSError, ValueError, RuntimeError) as err:
        if created:
            session_store.safe_remove_work_dir(work_dir, expected_repo_root=repo_root)
        _log(f"failed to prepare review workspace: {err}")
        return 1

    _emit_json(
        {
            "repo_root": str(repo_root),
            "is_git_repo": baseline["is_git_repo"],
            "work_dir": str(work_dir),
            "baseline_path": str(baseline_path),
            "digest": baseline["digest"],
            "diff": diff_meta,
        }
    )
    return 0


def _load_jobs(
    jobs_path: Path,
    repo_root: Path,
    work_dir: Path,
    *,
    config_path: Path | None = None,
) -> list[adapters.AdapterRequest]:
    if jobs_path.is_symlink():
        raise ValueError(f"jobs.json must not be a symlink: {jobs_path}")
    if jobs_path.stat().st_size > MAX_JOBS_FILE_BYTES:
        raise ValueError(f"jobs.json exceeds max size limit ({MAX_JOBS_FILE_BYTES} bytes)")
    raw = json.loads(jobs_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("jobs.json must be a non-empty JSON array")
    if len(raw) > MAX_JOBS:
        raise ValueError(f"jobs.json exceeds maximum job count ({MAX_JOBS})")

    requests: list[adapters.AdapterRequest] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw):
        req = adapters.parse_job_entry(
            entry,
            idx,
            seen_ids=seen_ids,
            repo_root=repo_root,
            work_dir=work_dir,
            validate_file=session_store.validate_workdir_file,
            job_id_re=JOB_ID_RE,
            max_timeout_sec=user_config.MAX_TIMEOUT_SEC,
            config_path=config_path,
        )
        requests.append(req)
    return requests


def _validate_request_budgets(
    requests: list[adapters.AdapterRequest], cfg: dict[str, Any]
) -> dict[str, tuple[str, str, dict[str, Any] | None]]:
    defaults_cache: dict[str, tuple[str, str, dict[str, Any] | None]] = {}
    for req in requests:
        cli, resolved_model, _ = registry.resolve_cli_and_model(req.cli, req.model, cfg)
        if cli not in adapters.DISPATCH:
            raise ValueError(f"job {req.job_id}: unsupported reviewer CLI: {req.cli}")
        eff_model = resolved_model
        if not eff_model or cli == "opencode":
            if cli not in defaults_cache:
                defaults_cache[cli] = adapters.resolve_local_defaults(cli, cfg)
            eff_model = resolved_model or defaults_cache[cli][0]
        budget = registry.lens_budget_for(cli, eff_model, cfg, whole_repo=req.whole_repo_cold)
        if len(req.lenses) > budget:
            raise ValueError(
                f"job {req.job_id}: requested {len(req.lenses)} lenses exceeds lens budget ({budget}) for {cli}"
            )
    return defaults_cache


def cmd_run(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo).expanduser().resolve()
    jobs_path = Path(args.jobs).expanduser()
    cfg_path = Path(args.config).expanduser() if getattr(args, "config", "") else None
    cfg = user_config.load_user_config(cfg_path)
    if cfg.get("error"):
        _log(str(cfg["error"]))
    if not repo_root.is_dir():
        _log(f"repository directory does not exist: {repo_root}")
        return 1
    if not jobs_path.is_file():
        _log(f"jobs file does not exist: {jobs_path}")
        return 1

    out_path: Path | None = None
    if args.out:
        try:
            out_path = session_store.validate_outside_repo(args.out, repo_root, "--out")
        except ValueError as err:
            _log(str(err))
            return 1

    def halt_dirty(path: str, baseline: dict[str, Any]) -> int:
        _emit_json(
            {
                "repo_root": str(repo_root),
                "work_dir": path,
                "cleaned_up": False,
                "workdir_retained_reason": "dirty_baseline",
                "baseline": baseline,
                "results": [],
                "coverage": {},
            },
            out_path,
        )
        return 3

    if not args.work_dir:
        return halt_dirty("", session_store.dirty_baseline_result("DIRTY (missing --work-dir from prepare)"))

    try:
        work_dir = session_store.validate_outside_repo(args.work_dir, repo_root, "--work-dir")
    except ValueError as err:
        _log(str(err))
        return 1

    if out_path in (
        work_dir / session_store.BASELINE_FILENAME,
        work_dir / dispatch.CHECKPOINT,
        work_dir / progress.FILENAME,
        work_dir / OWNER_MARKER,
        jobs_path.resolve(),
    ):
        raise ValueError("--out conflicts with review inputs or state")
    baseline_before, dirty_pre = session_store.load_baseline_strict(work_dir, repo_root)
    if dirty_pre is not None or baseline_before is None:
        return halt_dirty(
            str(work_dir), dirty_pre or session_store.dirty_baseline_result("DIRTY (missing pre-run baseline)")
        )

    try:
        requests = _load_jobs(jobs_path, repo_root, work_dir, config_path=cfg_path)
        snapshot = work_dir / progress.FILENAME
        if snapshot in (jobs_path.resolve(), Path(cfg["path"]).resolve()) or any(
            snapshot in (req.brief_path, req.diff_path) for req in requests
        ):
            raise ValueError("progress file conflicts with review inputs")
        previous = {req.previous_digest for req in requests if req.previous_digest}
        if previous and previous != {baseline_before["digest"]}:
            raise ValueError("previous_digest differs from prepare. Start a fresh Cold review.")
        if previous or args.only:
            preflight = workspace.verify_baseline(repo_root, baseline_before)
            if not preflight["clean"]:
                return halt_dirty(str(work_dir), preflight)
        defaults_cache = _validate_request_budgets(requests, cfg)
    except (OSError, ValueError, TypeError) as err:
        _log(f"failed to parse jobs: {err}")
        return 1

    if out_path:
        if any(out_path in (req.brief_path, req.diff_path) for req in requests):
            raise ValueError("--out conflicts with review inputs")
        out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        results = dispatch.execute(requests, cfg, defaults_cache, args.only, baseline_before["digest"], out_path, _log)
    except (ValueError, OSError) as err:
        _log(f"dispatch failed: {err}")
        check = workspace.verify_baseline(repo_root, baseline_before)
        if not check["clean"]:
            return halt_dirty(str(work_dir), check)
        return 1

    has_failed_job = any(r["status"] != "success" for r in results)
    has_gaps = any("partial" in r["lens_coverage"].values() for r in results)
    baseline_check, cleaned_up, retained_reason = session_store.finalize_session(
        repo_root,
        work_dir,
        baseline_before,
        keep_workdir=args.keep_workdir
        or (has_gaps and not has_failed_job)
        or bool(out_path and session_store.is_within(out_path, work_dir)),
        has_failed_job=has_failed_job,
    )
    if not cleaned_up and baseline_check["clean"]:
        dispatch.save_checkpoint(work_dir, baseline_before["digest"], requests, results, clean=True)
    _emit_json(
        {
            "repo_root": str(repo_root),
            "work_dir": str(work_dir),
            "cleaned_up": cleaned_up,
            "workdir_retained_reason": retained_reason,
            "baseline": baseline_check,
            "results": results,
            "coverage": dispatch.coverage(results),
        },
        out_path,
    )
    return 0 if baseline_check["clean"] else 3


def cmd_verify(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo).expanduser().resolve()
    if not repo_root.is_dir():
        _log(f"repository directory does not exist: {repo_root}")
        return 1
    try:
        work_dir = session_store.validate_outside_repo(args.work_dir, repo_root, "--work-dir")
    except ValueError as err:
        _log(str(err))
        return 1

    baseline_before, dirty_pre = session_store.load_baseline_strict(work_dir, repo_root)
    if dirty_pre is not None or baseline_before is None:
        _emit_json(
            {
                "repo_root": str(repo_root),
                "work_dir": str(work_dir),
                "cleaned_up": False,
                "workdir_retained_reason": "dirty_baseline",
                "baseline": dirty_pre or session_store.dirty_baseline_result("DIRTY (missing pre-run baseline)"),
            }
        )
        return 3

    baseline_check, cleaned_up, retained_reason = session_store.finalize_session(
        repo_root,
        work_dir,
        baseline_before,
        keep_workdir=args.keep_workdir,
    )
    _emit_json(
        {
            "repo_root": str(repo_root),
            "work_dir": str(work_dir),
            "cleaned_up": cleaned_up,
            "workdir_retained_reason": retained_reason,
            "baseline": baseline_check,
        }
    )
    return 0 if baseline_check["clean"] else 3


def cmd_cleanup(args: argparse.Namespace) -> int:
    raw = Path(args.work_dir).expanduser()
    if not session_store.safe_remove_work_dir(raw):
        _log(f"refusing to remove non-{TOOL_NAME} temp directory: {raw}")
        return 1
    _emit_json({"cleaned": str(raw.resolve())})
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _emit_json(progress.status(Path(args.work_dir).expanduser(), args.wait, args.since))
    return 0


def cmd_cancel(args: argparse.Namespace) -> int:
    if not JOB_ID_RE.fullmatch(args.only):
        raise ValueError("invalid Batch ID")
    dispatch.cancel(Path(args.work_dir).expanduser(), args.only)
    _emit_json({"cancel_requested": args.only})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=f"{TOOL_NAME} deterministic review runner")
    sub = parser.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe", help="Read-only probe of installed reviewer CLIs and local defaults")
    p_probe.add_argument("--cli", default="", help="Comma-separated CLI names (default: all registered CLIs)")
    p_probe.add_argument("--offline", action="store_true", help="Skip external model listing (opencode models)")
    p_probe.add_argument("--config", default="", help="Optional path to user config JSON")

    p_prep = sub.add_parser("prepare", help="Create temp work_dir, SHA-256 baseline, and filtered diff.patch")
    p_prep.add_argument("--repo", required=True, help="Target repository root")
    p_prep.add_argument("--diff", default="", help="Diff spec: HEAD, BRANCH, or git range")
    p_prep.add_argument(
        "--paths", action="append", default=[], help="Comma-separated or repeated repo-relative paths for diff.patch"
    )
    p_prep.add_argument("--keep-build", action="store_true", help="Keep dist/build files in diff")
    p_prep.add_argument("--max-file-lines", type=int, default=workspace.DEFAULT_MAX_FILE_DIFF_LINES)
    p_prep.add_argument("--work-dir", default="", help="Optional existing work directory outside repo")

    p_run = sub.add_parser("run", help="Run reviewer batches in parallel and verify Zero-write baseline")
    p_run.add_argument("--repo", required=True, help="Target repository root")
    p_run.add_argument("--jobs", required=True, help="Path to jobs JSON array")
    p_run.add_argument("--work-dir", default="", help="Work directory from prepare")
    p_run.add_argument("--keep-workdir", action="store_true", help="Keep temp directory after run")
    p_run.add_argument("--out", default="", help="Optional path outside repo to save JSON summary")
    p_run.add_argument("--config", default="", help="Optional path to user config JSON")

    p_run.add_argument("--only", help="Rerun comma-separated Batch IDs from a retained review and merge results")
    p_status = sub.add_parser("status", help="Check Reviewer startup and progress without reading reports")
    p_status.add_argument("--work-dir", required=True)
    p_status.add_argument("--wait", type=int, default=0, help="Wait up to 60 seconds for startup or a change")
    p_status.add_argument("--since", default="", help="Revision from the previous status response")
    sub.add_parser("watch", help="Show live progress of the reviews in this project, refreshed every second")
    p_cancel = sub.add_parser("cancel", help="Request cancellation of one active Batch")
    p_cancel.add_argument("--work-dir", required=True)
    p_cancel.add_argument("--only", required=True, help="Batch ID")

    p_verify = sub.add_parser("verify", help="Verify Zero-write baseline after local review and clean up work_dir")
    p_verify.add_argument("--repo", required=True, help="Target repository root")
    p_verify.add_argument("--work-dir", required=True, help="Work directory from prepare")
    p_verify.add_argument("--keep-workdir", action="store_true", help="Keep temp directory after verification")

    p_clean = sub.add_parser("cleanup", help=f"Remove a {TEMP_DIR_PREFIX}* temp directory")
    p_clean.add_argument("--work-dir", required=True, help="Temp work directory to delete")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "probe": cmd_probe,
        "prepare": cmd_prepare,
        "run": cmd_run,
        "status": cmd_status,
        "watch": lambda _args: progress_view.watch(),
        "cancel": cmd_cancel,
        "verify": cmd_verify,
        "cleanup": cmd_cleanup,
    }
    handler = handlers.get(args.command)
    try:
        if (
            args.command in ("prepare", "run", "verify", "cleanup")
            and args.work_dir
            and Path(args.work_dir).expanduser().is_dir()
        ):
            with dispatch.exclusive(Path(args.work_dir).expanduser()):
                return handler(args)
        return handler(args)
    except (ValueError, OSError) as err:
        _log(f"{args.command} failed: {err}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
