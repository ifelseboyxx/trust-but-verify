"""SHA-256 Zero-write baseline capture and verification for Git and non-Git workspaces."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Large dependency/tooling directories skipped in non-Git mode (disclosed in SECURITY.md).
# Note: __pycache__ is intentionally NOT skipped so Python bytecode writes are caught as DIRTY.
NON_GIT_SKIP_DIRS: frozenset[str] = frozenset({".git", "node_modules", ".venv", "venv", ".pytest_cache"})


def safe_display_path(rel_path: str) -> str:
    """Format POSIX surrogate-escaped filenames losslessly for UTF-8 reports and JSON keys."""
    return rel_path.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="backslashreplace")


def hash_file_entry(hasher: Any, rel_path: str, full_path: Path) -> None:
    st = os.lstat(full_path)
    hasher.update(rel_path.encode("utf-8", errors="surrogateescape"))
    hasher.update(b"\0")
    mode = stat.S_IMODE(st.st_mode)
    if stat.S_ISLNK(st.st_mode):
        hasher.update(b"L:")
        hasher.update(os.readlink(full_path).encode("utf-8", errors="surrogateescape"))
    elif stat.S_ISDIR(st.st_mode):
        hasher.update(f"D:{mode:o}".encode("ascii"))
    elif stat.S_ISREG(st.st_mode):
        hasher.update(f"F:{mode:o}:".encode("ascii"))
        file_hash = hashlib.sha256()
        with full_path.open("rb") as fh:
            for block in iter(lambda: fh.read(65536), b""):
                file_hash.update(block)
        hasher.update(file_hash.hexdigest().encode("ascii"))
    else:
        hasher.update(f"O:{st.st_mode:o}".encode("ascii"))
    hasher.update(b"\n")


def _entry_digest(rel_path: str, full_path: Path, *, allow_missing: bool = False) -> str:
    h = hashlib.sha256()
    try:
        hash_file_entry(h, rel_path, full_path)
    except FileNotFoundError:
        if not allow_missing:
            raise
        h.update(rel_path.encode("utf-8", errors="surrogateescape"))
        h.update(b"\0MISSING\n")
    return h.hexdigest()


def _parse_porcelain_paths(raw: bytes) -> dict[str, str]:
    """Return map of lossless display rel_path -> status code from git status --porcelain -uall -z."""
    entries: dict[str, str] = {}
    tokens = raw.split(b"\0")
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if len(entry) <= 3:
            continue
        status = entry[:2].decode("utf-8", errors="replace")
        rel = safe_display_path(os.fsdecode(entry[3:]))
        entries[rel] = status
        if ("R" in status or "C" in status) and idx < len(tokens):
            old_rel = safe_display_path(os.fsdecode(tokens[idx]))
            idx += 1
            if old_rel:
                entries[old_rel] = status + "<-"
    return entries


def _capture_error(repo_str: str, is_git: bool, head: str, msg: str) -> dict[str, Any]:
    return {
        "repo_root": repo_str,
        "is_git_repo": is_git,
        "head": head,
        "porcelain": {},
        "digest": "",
        "capture_error": msg,
    }


def _check_ignored(
    repo_root: Path,
    paths: list[str],
    git_cmd_stdin: Callable[..., subprocess.CompletedProcess[bytes]],
) -> set[str]:
    stdin_payload = b"\0".join(os.fsencode(p) for p in paths)
    proc = git_cmd_stdin(repo_root, stdin_payload, "check-ignore", "-z", "--stdin")
    if proc.returncode not in (0, 1):
        err = proc.stderr.decode("utf-8", errors="replace").strip()[:160]
        raise OSError(f"git check-ignore failed (exit={proc.returncode}): {err}")
    return {os.fsdecode(p) for p in proc.stdout.split(b"\0") if p}


def _find_unignored_empty_dirs(
    repo_root: Path,
    known_files: list[str],
    git_cmd_stdin: Callable[..., subprocess.CompletedProcess[bytes]],
) -> list[str]:
    known_dirs: set[str] = set()
    for rel in known_files:
        cur = os.path.dirname(rel)
        while cur and cur not in known_dirs:
            known_dirs.add(cur)
            cur = os.path.dirname(cur)

    walk_errors: list[OSError] = []
    candidates: list[str] = []
    for root, dirs, _names in os.walk(repo_root, onerror=walk_errors.append):
        kept: list[str] = []
        root_path = Path(root)
        for d in sorted(dirs):
            if d == ".git" and root_path == repo_root:
                continue
            full_d = root_path / d
            if full_d.is_symlink():
                continue
            rel_d = os.fsdecode(full_d.relative_to(repo_root))
            if rel_d in known_dirs:
                kept.append(d)
            else:
                candidates.append(rel_d)
        dirs[:] = kept
    if walk_errors:
        raise walk_errors[0]

    found: list[str] = []
    frontier = candidates
    while frontier:
        ignored = _check_ignored(repo_root, frontier, git_cmd_stdin)
        active = [c for c in frontier if c not in ignored]
        found.extend(active)
        next_frontier: list[str] = []
        for rel in active:
            with os.scandir(repo_root / rel) as it:
                for entry in sorted(it, key=lambda e: e.name):
                    if entry.is_dir(follow_symlinks=False):
                        next_frontier.append(os.fsdecode(Path(entry.path).relative_to(repo_root)))
        frontier = next_frontier
    return sorted(set(found))


def capture_baseline(
    repo_root: Path,
    *,
    git_cmd: Callable[..., subprocess.CompletedProcess[bytes]],
    git_cmd_stdin: Callable[..., subprocess.CompletedProcess[bytes]],
    is_git_fn: Callable[[Path], bool],
) -> dict[str, Any]:
    """Capture workspace git refs, tracked/untracked disk hashes, empty dirs, and non-Git tree digest."""
    repo_str = str(repo_root.resolve())
    try:
        git_repo = is_git_fn(repo_root)
    except (OSError, subprocess.TimeoutExpired) as err:
        return _capture_error(repo_str, True, "", f"git probe failed: {err}")

    if git_repo:
        try:
            top_proc = git_cmd(repo_root, "rev-parse", "--show-toplevel")
            if top_proc.returncode != 0:
                err = top_proc.stderr.decode("utf-8", errors="replace").strip()[:160]
                return _capture_error(
                    repo_str, True, "", f"git show-toplevel failed (exit={top_proc.returncode}): {err}"
                )
            top_raw = os.fsdecode(top_proc.stdout.strip())
            if top_raw and Path(top_raw).resolve() != Path(repo_str):
                return _capture_error(
                    repo_str,
                    True,
                    "",
                    f"repo path is a subdirectory of Git repository {top_raw}; pass --repo {top_raw} with --paths",
                )
            head_proc = git_cmd(repo_root, "rev-parse", "--verify", "HEAD")
            head = head_proc.stdout.decode("utf-8", errors="replace").strip() if head_proc.returncode == 0 else ""
            status_proc = git_cmd(repo_root, "status", "--porcelain", "-uall", "-z")
            diff_proc = git_cmd(repo_root, "diff", "--no-ext-diff", "--no-textconv")
            cached_proc = git_cmd(repo_root, "diff", "--cached", "--no-ext-diff", "--no-textconv")
            tracked_proc = git_cmd(repo_root, "ls-files", "-z")
            untracked_proc = git_cmd(repo_root, "ls-files", "--others", "--exclude-standard", "-z")
            refs_proc = git_cmd(repo_root, "show-ref")
        except (OSError, subprocess.TimeoutExpired) as err:
            return _capture_error(repo_str, True, "", f"git baseline command failed: {err}")

        for label, proc in (
            ("git status", status_proc),
            ("git diff", diff_proc),
            ("git diff --cached", cached_proc),
            ("git ls-files", tracked_proc),
            ("git ls-files --others", untracked_proc),
        ):
            if proc.returncode != 0:
                err = proc.stderr.decode("utf-8", errors="replace").strip()[:160]
                return _capture_error(repo_str, True, head, f"{label} failed (exit={proc.returncode}): {err}")
        refs_ok = refs_proc.returncode == 0 or (
            refs_proc.returncode == 1 and not refs_proc.stdout and not refs_proc.stderr
        )
        if not refs_ok:
            err = refs_proc.stderr.decode("utf-8", errors="replace").strip()[:160]
            return _capture_error(repo_str, True, head, f"git show-ref failed (exit={refs_proc.returncode}): {err}")

        entries = _parse_porcelain_paths(status_proc.stdout)
        tracked = sorted({os.fsdecode(p) for p in tracked_proc.stdout.split(b"\0") if p})
        untracked = sorted({os.fsdecode(p) for p in untracked_proc.stdout.split(b"\0") if p})

        # Follow-ups compare digests across sessions, including identical trees at different roots or commits.
        hasher = hashlib.sha256(os.fsencode(repo_str) + b"\0git\0" + head.encode("ascii") + b"\0")
        hasher.update(status_proc.stdout)
        hasher.update(refs_proc.stdout)
        hasher.update(b"\0--DIFF--\0")
        hasher.update(diff_proc.stdout)
        hasher.update(b"\0--CACHED--\0")
        hasher.update(cached_proc.stdout)
        try:
            empty_dirs = _find_unignored_empty_dirs(repo_root, tracked + untracked, git_cmd_stdin)
            hasher.update(b"\0--TRACKED--\0")
            for rel in tracked:
                digest = _entry_digest(rel, repo_root / rel, allow_missing=True)
                disp = safe_display_path(rel)
                entries[disp] = f"{entries.get(disp, 'T')}|{digest[:16]}"
                hasher.update(digest.encode("ascii"))
            hasher.update(b"\0--UNTRACKED--\0")
            for rel in untracked:
                digest = _entry_digest(rel, repo_root / rel, allow_missing=False)
                disp = safe_display_path(rel)
                entries[disp] = f"{entries.get(disp, '??')}|{digest[:16]}"
                hasher.update(digest.encode("ascii"))
            hasher.update(b"\0--EMPTY-DIRS--\0")
            for rel in empty_dirs:
                digest = _entry_digest(rel, repo_root / rel, allow_missing=False)
                disp = safe_display_path(rel)
                entries[disp] = f"D|{digest[:16]}"
                hasher.update(digest.encode("ascii"))
        except (OSError, subprocess.TimeoutExpired) as err:
            return _capture_error(repo_str, True, head, f"workspace file hash failed: {err}")

        return {
            "repo_root": repo_str,
            "is_git_repo": True,
            "head": head,
            "porcelain": entries,
            "digest": hasher.hexdigest(),
            "capture_error": "",
        }

    hasher = hashlib.sha256(os.fsencode(repo_str) + b"\0dir\0")
    files: dict[str, str] = {}
    walk_errors: list[str] = []

    def _record(full: Path) -> None:
        raw_rel = os.fsdecode(full.relative_to(repo_root))
        try:
            digest = _entry_digest(raw_rel, full, allow_missing=False)
        except OSError as err:
            walk_errors.append(str(err))
            return
        files[safe_display_path(raw_rel)] = digest
        hasher.update(digest.encode("ascii"))

    for root, dirs, names in os.walk(repo_root, onerror=lambda err: walk_errors.append(str(err))):
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d in NON_GIT_SKIP_DIRS:
                continue
            full_dir = Path(root) / d
            _record(full_dir)
            if not full_dir.is_symlink():
                kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in sorted(names):
            if name != ".DS_Store":
                _record(Path(root) / name)
    if walk_errors:
        return _capture_error(repo_str, False, "", f"directory walk failed: {walk_errors[0][:160]}")
    return {
        "repo_root": repo_str,
        "is_git_repo": False,
        "head": "",
        "porcelain": files,
        "digest": hasher.hexdigest(),
        "capture_error": "",
    }


def verify_baseline(
    repo_root: Path,
    before: dict[str, Any],
    *,
    capture_fn: Callable[[Path], dict[str, Any]],
) -> dict[str, Any]:
    """Verify workspace remained strictly read-only compared to pre-run baseline."""
    after = capture_fn(repo_root)
    capture_err = before.get("capture_error") or after.get("capture_error") or ""
    if capture_err:
        return {
            "clean": False,
            "head_changed": False,
            "digest_changed": True,
            "changed_files": [],
            "detail": f"DIRTY (baseline capture failed; cannot verify zero-write: {capture_err})",
        }
    head_changed = before.get("head", "") != after.get("head", "")
    before_map = before.get("porcelain") or {}
    after_map = after.get("porcelain") or {}
    changed_files = sorted(p for p in set(before_map) | set(after_map) if before_map.get(p) != after_map.get(p))
    digest_changed = before.get("digest") != after.get("digest")
    clean = not head_changed and not changed_files and not digest_changed

    if clean:
        detail = "CLEAN (git status, refs, and workspace SHA-256 digest unchanged)"
    else:
        reasons: list[str] = []
        if head_changed:
            reasons.append(f"HEAD changed: {before.get('head', '')[:8]} -> {after.get('head', '')[:8]}")
        if changed_files:
            sample = ", ".join(changed_files[:10])
            suffix = f" (+{len(changed_files) - 10} more)" if len(changed_files) > 10 else ""
            reasons.append(f"changed files: {sample}{suffix}")
        if digest_changed and not reasons:
            reasons.append("workspace content or git refs SHA-256 digest changed")
        detail = "DIRTY (" + "; ".join(reasons) + ")"

    return {
        "clean": clean,
        "digest": after["digest"] if clean else None,
        "head_changed": head_changed,
        "digest_changed": digest_changed,
        "changed_files": changed_files,
        "detail": detail,
    }
