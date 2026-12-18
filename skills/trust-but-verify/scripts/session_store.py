"""Review session lifecycle: repo-outside workdirs, strict baseline binding, and race-free cleanup."""

from __future__ import annotations

import datetime
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any

import safe_io
import workspace

# Re-export safe I/O helpers for existing callers and tests.
NOFOLLOW_FLAG = safe_io.NOFOLLOW_FLAG
DIR_OPEN_FLAGS = safe_io.DIR_OPEN_FLAGS
is_within = safe_io.is_within
validate_outside_repo = safe_io.validate_outside_repo
write_safe_bytes = safe_io.write_safe_bytes
write_safe_text = safe_io.write_safe_text
open_safe_write_text = safe_io.open_safe_write_text
prepare_external_output_file = safe_io.prepare_external_output_file

TOOL_NAME = "trust-but-verify"
TEMP_DIR_PREFIX = f"{TOOL_NAME}-"
OWNER_MARKER = f".{TOOL_NAME}-owner.json"
BASELINE_FILENAME = "baseline.json"
NONBLOCK_FLAG = getattr(os, "O_NONBLOCK", 0)
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)


def write_owner_marker(work_dir: Path, repo_root: Path | None = None) -> None:
    marker = work_dir / OWNER_MARKER
    if marker.is_symlink():
        raise ValueError(f"owner marker must not be a symlink: {marker}")
    if not marker.exists():
        meta: dict[str, Any] = {
            "tool": TOOL_NAME,
            "pid": os.getpid(),
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        if repo_root is not None:
            meta["repo_root"] = str(repo_root.resolve())
        write_safe_text(marker, json.dumps(meta, ensure_ascii=False), root_dir=work_dir)


def _check_temp_candidates_outside_repo(repo_res: Path) -> None:
    """Fail closed before tempfile.gettempdir() can write a probe file inside repo_root."""
    if tempfile.tempdir is not None:
        if is_within(Path(tempfile.tempdir).expanduser().resolve(), repo_res):
            raise ValueError(f"temp root must not be inside the target repository: {tempfile.tempdir}")
        return
    for var in ("TMPDIR", "TEMP", "TMP"):
        raw = os.environ.get(var)
        if not raw:
            continue
        cand = Path(raw).expanduser().resolve()
        if is_within(cand, repo_res):
            raise ValueError(f"{var} must not be inside the target repository: {cand}")
        if cand.is_dir() and os.access(cand, os.W_OK | os.X_OK):
            return
    for fallback in ("/tmp", "/var/tmp", "/usr/tmp"):
        try:
            fb_res = Path(fallback).resolve()
        except OSError:
            continue
        if is_within(fb_res, repo_res):
            raise ValueError(f"temp root must not be inside the target repository: {fb_res}")
        if fb_res.is_dir() and os.access(fb_res, os.W_OK | os.X_OK):
            return
    cwd_res = Path.cwd().resolve()
    if is_within(cwd_res, repo_res):
        raise ValueError(f"temp root must not be inside the target repository: {cwd_res}")


def _safe_tmp_root(expected_repo_root: Path | None = None) -> Path | None:
    """Resolve system temp root without ever allowing tempfile.gettempdir() to probe inside repo_root."""
    if expected_repo_root is not None:
        try:
            _check_temp_candidates_outside_repo(expected_repo_root.resolve())
        except ValueError:
            return None
    tmp_root = Path(tempfile.gettempdir()).resolve()
    if expected_repo_root is not None and is_within(tmp_root, expected_repo_root.resolve()):
        return None
    return tmp_root


def create_work_dir(repo_root: Path, explicit: str | None = None) -> tuple[Path, bool]:
    repo_res = repo_root.resolve()
    if explicit:
        path = validate_outside_repo(explicit, repo_res, "--work-dir")
        existed = path.exists()
        path.mkdir(parents=True, exist_ok=True)
        if not existed:
            write_owner_marker(path, repo_res)
        return path, not existed

    _check_temp_candidates_outside_repo(repo_res)
    tmp_root = Path(tempfile.gettempdir()).resolve()
    if is_within(tmp_root, repo_res):
        raise ValueError(f"temp root must not be inside the target repository: {tmp_root}")
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = Path(tempfile.mkdtemp(prefix=f"{TEMP_DIR_PREFIX}{ts}-", dir=str(tmp_root))).resolve()
    if is_within(path, repo_res) or is_within(repo_res, path):
        try:
            os.rmdir(path)
        except OSError:
            pass
        raise ValueError(f"created temp work_dir overlaps target repository: {path}")
    write_owner_marker(path, repo_res)
    return path, True


def validate_workdir_file(raw_path: str, work_dir: Path, field_name: str, job_id: str) -> Path:
    raw = Path(raw_path).expanduser()
    if raw.is_symlink():
        raise ValueError(f"job {job_id}: {field_name} must not be a symlink: {raw}")
    resolved = raw.resolve()
    if not is_within(resolved, work_dir):
        raise ValueError(f"job {job_id}: {field_name} must live inside work_dir: {resolved}")
    if not resolved.is_file():
        raise ValueError(f"job {job_id}: missing {field_name}: {resolved}")
    return resolved


def stage_attachments(work_dir: Path, brief: Path, diff: Path | None) -> list[Path]:
    """Give each invocation a fresh read scope, including when a job ID is reused."""
    directory = Path(tempfile.mkdtemp(prefix="attachments-", dir=work_dir))
    staged = [directory / "brief.md"]
    text = brief.read_text(encoding="utf-8", errors="replace")
    if diff is not None:
        staged.append(directory / "diff.patch")
        write_safe_bytes(staged[1], diff.read_bytes(), root_dir=work_dir)
        for path in {str(diff), str(diff.resolve())}:
            text = text.replace(path, "attached diff.patch")
    for prefix in {str(work_dir), str(work_dir.resolve())}:
        text = text.replace(prefix, "attachment directory")
    write_safe_text(staged[0], text, root_dir=work_dir)
    return staged


def save_baseline(work_dir: Path, repo_root: Path, baseline: dict[str, Any]) -> Path:
    stamped = dict(baseline)
    stamped["repo_root"] = str(repo_root.resolve())
    baseline_path = work_dir / BASELINE_FILENAME
    write_safe_text(baseline_path, json.dumps(stamped, ensure_ascii=False, indent=2), root_dir=work_dir, mode=0o400)
    return baseline_path


def dirty_baseline_result(detail: str) -> dict[str, Any]:
    return {
        "clean": False,
        "head_changed": False,
        "digest_changed": True,
        "changed_files": [],
        "detail": detail,
    }


def load_baseline_strict(work_dir: Path, repo_root: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Load pre-run baseline.json fail-closed; verifies symlink safety, schema, capture_error, and repo binding."""
    baseline_path = work_dir / BASELINE_FILENAME
    if baseline_path.is_symlink():
        return None, dirty_baseline_result("DIRTY (baseline.json must not be a symlink; cannot verify zero-write)")
    resolved = baseline_path.resolve()
    if not is_within(resolved, work_dir) or not resolved.is_file():
        return None, dirty_baseline_result("DIRTY (missing baseline.json; run prepare before run/verify)")
    try:
        loaded = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, dirty_baseline_result("DIRTY (unreadable or corrupt baseline.json; cannot verify zero-write)")
    if not isinstance(loaded, dict):
        return None, dirty_baseline_result("DIRTY (invalid baseline.json structure; cannot verify zero-write)")
    if loaded.get("capture_error"):
        return None, dirty_baseline_result(
            f"DIRTY (pre-run baseline capture failed; cannot verify zero-write: {loaded['capture_error']})"
        )
    digest = loaded.get("digest")
    if not isinstance(digest, str) or not SHA256_HEX_RE.match(digest):
        return None, dirty_baseline_result("DIRTY (baseline.json has invalid SHA-256 digest; cannot verify zero-write)")
    bound_repo = loaded.get("repo_root")
    if not isinstance(bound_repo, str) or not bound_repo.strip():
        return None, dirty_baseline_result("DIRTY (baseline.json missing repo_root binding; cannot verify zero-write)")
    expected_repo = str(repo_root.resolve())
    if bound_repo != expected_repo:
        return None, dirty_baseline_result(
            f"DIRTY (baseline.json belongs to a different repository: {bound_repo} != {expected_repo})"
        )
    porcelain = loaded.get("porcelain")
    valid_porcelain = isinstance(porcelain, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in porcelain.items()
    )
    valid_types = isinstance(loaded.get("is_git_repo"), bool) and isinstance(loaded.get("head"), str)
    if not valid_types or not valid_porcelain:
        return None, dirty_baseline_result("DIRTY (baseline.json has invalid schema fields; cannot verify zero-write)")
    return loaded, None


def _verify_owner_marker_fd(dir_fd: int, expected_repo_root: Path | None) -> bool:
    try:
        m_fd = os.open(OWNER_MARKER, os.O_RDONLY | NOFOLLOW_FLAG | NONBLOCK_FLAG, dir_fd=dir_fd)
    except OSError:
        return False
    try:
        m_st = os.fstat(m_fd)
        if not stat.S_ISREG(m_st.st_mode):
            os.close(m_fd)
            return False
        fh = os.fdopen(m_fd, "r", encoding="utf-8")
    except OSError:
        try:
            os.close(m_fd)
        except OSError:
            pass
        return False
    except BaseException:
        try:
            os.close(m_fd)
        except OSError:
            pass
        raise
    try:
        with fh:
            meta = json.loads(fh.read())
    except (OSError, ValueError):
        return False
    if not isinstance(meta, dict) or meta.get("tool") != TOOL_NAME:
        return False
    return not (
        expected_repo_root is not None
        and meta.get("repo_root")
        and str(meta["repo_root"]) != str(expected_repo_root.resolve())
    )


def is_safe_temp_dir(path: Path, *, expected_repo_root: Path | None = None) -> bool:
    raw = path.expanduser()
    try:
        st = os.lstat(raw)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    resolved = raw.resolve()
    tmp_root = _safe_tmp_root(expected_repo_root)
    if tmp_root is None:
        return False
    try:
        rel = resolved.relative_to(tmp_root)
    except ValueError:
        return False
    if len(rel.parts) != 1 or not resolved.name.startswith(TEMP_DIR_PREFIX):
        return False
    try:
        dir_fd = os.open(str(resolved), DIR_OPEN_FLAGS)
    except OSError:
        return False
    try:
        return _verify_owner_marker_fd(dir_fd, expected_repo_root)
    finally:
        os.close(dir_fd)


def _clear_dir_fd(dir_fd: int) -> None:
    """Recursively remove directory contents anchored strictly to open dir_fd (no path re-resolution)."""
    for entry_name in os.listdir(dir_fd):
        st = os.lstat(entry_name, dir_fd=dir_fd)
        if stat.S_ISDIR(st.st_mode):
            sub_fd = os.open(entry_name, DIR_OPEN_FLAGS, dir_fd=dir_fd)
            try:
                _clear_dir_fd(sub_fd)
            finally:
                os.close(sub_fd)
            os.rmdir(entry_name, dir_fd=dir_fd)
        else:
            os.unlink(entry_name, dir_fd=dir_fd)


def safe_remove_work_dir(path: Path, *, expected_repo_root: Path | None = None) -> bool:
    """Race-free dir_fd-anchored removal of an owner-marked temp work_dir."""
    if not is_safe_temp_dir(path, expected_repo_root=expected_repo_root):
        return False
    target = path.expanduser().resolve()
    tmp_root = _safe_tmp_root(expected_repo_root)
    if tmp_root is None:
        return False
    name = target.name
    if not name.startswith(TEMP_DIR_PREFIX) or "/" in name:
        return False
    try:
        parent_fd = os.open(str(tmp_root), DIR_OPEN_FLAGS)
    except OSError:
        return not target.exists()
    try:
        try:
            dir_fd = os.open(name, DIR_OPEN_FLAGS, dir_fd=parent_fd)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        try:
            if not _verify_owner_marker_fd(dir_fd, expected_repo_root):
                return False
            _clear_dir_fd(dir_fd)
        finally:
            os.close(dir_fd)
        os.rmdir(name, dir_fd=parent_fd)
    except OSError:
        return not target.exists()
    finally:
        os.close(parent_fd)
    return not target.exists()


def finalize_session(
    repo_root: Path,
    work_dir: Path,
    baseline_before: dict[str, Any],
    *,
    keep_workdir: bool = False,
    has_failed_job: bool = False,
) -> tuple[dict[str, Any], bool, str]:
    baseline_check = workspace.verify_baseline(repo_root, baseline_before)
    retained_reason = ""
    if not baseline_check["clean"]:
        retained_reason = "dirty_baseline"
    elif keep_workdir:
        retained_reason = "keep_workdir"
    elif has_failed_job:
        retained_reason = "failed_job"
    if retained_reason:
        return baseline_check, False, retained_reason
    cleaned_up = safe_remove_work_dir(work_dir, expected_repo_root=repo_root)
    if not cleaned_up:
        retained_reason = "unmanaged_or_external_workdir"
    return baseline_check, cleaned_up, retained_reason
