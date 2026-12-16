"""Workspace diff generation, filtering, and SHA-256 Zero-write baseline checks."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import baseline_gate
import safe_io

LOCKFILE_EXACT_NAMES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "bun.lock",
        "bun.lockb",
        "Cargo.lock",
        "poetry.lock",
        "uv.lock",
        "Gemfile.lock",
        "composer.lock",
        "Pipfile.lock",
        "flake.lock",
    }
)

BINARY_SUFFIXES: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf")
BUILD_SUFFIXES: tuple[str, ...] = (".map", ".tsbuildinfo")
NON_GIT_SKIP_DIRS = baseline_gate.NON_GIT_SKIP_DIRS

DEFAULT_MAX_FILE_DIFF_LINES = 500
MAX_PATCH_BYTES = 4 * 1024 * 1024
GIT_DANGEROUS_ENV_VARS: tuple[str, ...] = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_EXTERNAL_DIFF",
    "GIT_EXEC_PATH",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_SSH",
    "GIT_SSH_COMMAND",
    "GIT_EDITOR",
    "GIT_PAGER",
)


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    for var in GIT_DANGEROUS_ENV_VARS:
        env.pop(var, None)
    safe_path = [p for p in env.get("PATH", "").split(os.pathsep) if p and os.path.isabs(p)]
    env["PATH"] = os.pathsep.join(safe_path)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git_cmd(repo_root: Path, command: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    # History patches can invoke a configured textconv driver even without --ext-diff.
    if command in ("log", "show"):
        args = ("--no-ext-diff", "--no-textconv", *args)
    return _git_cmd_stdin(repo_root, None, command, *args)


def _git_cmd_stdin(repo_root: Path, stdin_bytes: bytes | None, *args: str) -> subprocess.CompletedProcess[bytes]:
    cmd = [
        "git",
        "--no-optional-locks",
        "-C",
        str(repo_root),
        "-c",
        "core.quotePath=false",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.untrackedCache=false",
        "-c",
        "color.ui=false",
        "-c",
        "color.diff=false",
        "-c",
        "diff.noprefix=false",
        "-c",
        "diff.mnemonicPrefix=false",
        *args,
    ]
    return subprocess.run(
        cmd,
        input=stdin_bytes,
        stdin=None if stdin_bytes is not None else subprocess.DEVNULL,
        capture_output=True,
        check=False,
        env=_git_env(),
        timeout=60,
    )


def _validate_diff_spec(repo_root: Path, diff_spec: str) -> None:
    if not diff_spec or any(ch.isspace() or ch == "\x00" for ch in diff_spec) or diff_spec.startswith("-"):
        raise ValueError(f"invalid --diff argument: {diff_spec!r}")
    if "..." in diff_spec:
        parts = diff_spec.split("...")
    elif ".." in diff_spec:
        parts = diff_spec.split("..")
    else:
        parts = [diff_spec]
    if len(parts) > 2:
        raise ValueError(f"invalid --diff range syntax: {diff_spec!r}")
    for ep in parts:
        if not ep:
            continue
        if ep.startswith("-"):
            raise ValueError(f"invalid --diff ref endpoint: {ep!r}")
        check = _git_cmd(repo_root, "rev-parse", "--verify", "--quiet", f"{ep}^{{commit}}")
        if check.returncode != 0:
            raise ValueError(f"unresolvable --diff git ref: {ep!r}")


def is_git_repo(repo_root: Path) -> bool:
    proc = _git_cmd(repo_root, "rev-parse", "--is-inside-work-tree")
    return proc.returncode == 0 and proc.stdout.strip() == b"true"


def git_toplevel(repo_root: Path) -> Path | None:
    proc = _git_cmd(repo_root, "rev-parse", "--show-toplevel")
    if proc.returncode != 0:
        return None
    raw = os.fsdecode(proc.stdout.strip())
    return Path(raw).resolve() if raw else None


def has_head_commit(repo_root: Path) -> bool:
    proc = _git_cmd(repo_root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    return proc.returncode == 0


def _ref_resolves(repo_root: Path, ref: str) -> bool:
    return _git_cmd(repo_root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0


def detect_default_branch(repo_root: Path) -> str:
    proc = _git_cmd(repo_root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if proc.returncode == 0:
        ref = proc.stdout.decode("utf-8", errors="replace").strip()
        if ref.startswith("origin/"):
            local_name = ref[len("origin/") :]
            if local_name and _ref_resolves(repo_root, local_name):
                return local_name
        if ref and _ref_resolves(repo_root, ref):
            return ref
    for candidate in ("main", "master", "origin/main", "origin/master"):
        if _ref_resolves(repo_root, candidate):
            return candidate
    return "HEAD"


_safe_display_path = baseline_gate.safe_display_path


def _strip_dot_slash(path: str) -> str:
    cleaned = path
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def classify_filtered_path(rel_path: str, keep_build: bool = False) -> str | None:
    """Return filter category ('lockfile' | 'build' | 'binary') or None if kept."""
    norm = _strip_dot_slash(rel_path.replace("\\", "/"))
    parts = [p for p in norm.split("/") if p]
    name = parts[-1] if parts else norm
    lower = name.lower()

    if name in LOCKFILE_EXACT_NAMES or lower.endswith(".lock"):
        return "lockfile"
    if lower.endswith(BINARY_SUFFIXES):
        return "binary"
    if keep_build:
        return None
    if any(p in ("dist", "build") for p in parts[:-1]):
        return "build"
    if ".min." in lower or lower.endswith(BUILD_SUFFIXES):
        return "build"
    return None


def _split_diff_sections(diff_text: str) -> list[tuple[str, str]]:
    """Split unified git diff into (rel_path, section_text) pairs."""
    if not diff_text.strip():
        return []
    sections: list[tuple[str, str]] = []
    current_lines: list[str] = []
    current_path = ""

    def _flush() -> None:
        if current_lines:
            sections.append((current_path, "".join(current_lines)))

    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            _flush()
            current_lines = [line]
            current_path = _extract_diff_path(line)
            continue
        current_lines.append(line)
    _flush()
    return sections


def _extract_diff_path(header_line: str) -> str:
    body = header_line[len("diff --git ") :].strip()
    marker = " b/"
    idx = body.rfind(marker)
    if idx != -1:
        return body[idx + len(marker) :].strip().strip('"')
    parts = body.split()
    if len(parts) >= 2:
        return parts[-1].removeprefix("b/").strip('"')
    return body


def _normalize_pathspecs(paths: list[str] | tuple[str, ...] | None) -> list[str]:
    norm: list[str] = []
    for raw in paths or ():
        item = raw.strip().replace("\\", "/")
        if not item or "\x00" in item or item.startswith(("-", ":", "/")) or ".." in [p for p in item.split("/") if p]:
            raise ValueError(f"invalid --paths entry: {raw!r}")
        cleaned = _strip_dot_slash(item).rstrip("/")
        if not cleaned or cleaned == "." or cleaned.startswith(("-", ":")):
            raise ValueError(f"invalid --paths entry: {raw!r}")
        if cleaned not in norm:
            norm.append(cleaned)
    return norm


def _list_git_paths(repo_root: Path, base_args: list[str], paths: list[str] | None = None) -> list[str]:
    args = list(base_args)
    if paths:
        args += ["--", *paths]
    proc = _git_cmd(repo_root, *args)
    if proc.returncode != 0 or not proc.stdout:
        return []
    return [os.fsdecode(p) for p in proc.stdout.split(b"\0") if p]


def _list_untracked_files(repo_root: Path, paths: list[str] | None = None) -> list[str]:
    return _list_git_paths(repo_root, ["ls-files", "--others", "--exclude-standard", "-z"], paths)


def _format_section(
    rel_path: str,
    section_text: str,
    *,
    keep_build: bool,
    max_file_lines: int,
) -> tuple[str, bool, bool]:
    category = classify_filtered_path(rel_path, keep_build=keep_build)
    if category is not None:
        return f"# [omitted: {category}] {rel_path}\n", True, False
    lines = section_text.splitlines(keepends=True)
    if len(lines) <= max_file_lines:
        text = section_text if section_text.endswith("\n") else section_text + "\n"
        return text, False, False
    omitted = len(lines) - max_file_lines
    head = "".join(lines[:max_file_lines])
    if not head.endswith("\n"):
        head += "\n"
    note = f"# [truncated: omitted {omitted} lines in {rel_path}; read the source file directly if needed]\n"
    return head + note, False, True


def generate_diff_patch(
    repo_root: Path,
    output_path: Path,
    *,
    diff_spec: str = "HEAD",
    keep_build: bool = False,
    max_file_lines: int = DEFAULT_MAX_FILE_DIFF_LINES,
    paths: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Generate a filtered, stat-prefixed diff.patch without modifying git index."""
    if isinstance(max_file_lines, bool) or not isinstance(max_file_lines, int) or max_file_lines < 1:
        raise ValueError(f"--max-file-lines must be a positive integer (>= 1), got {max_file_lines!r}")
    if not is_git_repo(repo_root):
        return {
            "path": None,
            "empty": True,
            "reason": "not_a_git_repo",
            "files_total": 0,
            "files_filtered": 0,
            "files_truncated": 0,
            "untracked_count": 0,
            "bytes": 0,
        }
    toplevel = git_toplevel(repo_root)
    if toplevel is not None and toplevel != repo_root.resolve():
        raise ValueError(
            f"--repo must point to the Git repository root ({toplevel}), not a subdirectory; "
            "use --paths to narrow scope"
        )

    is_working_tree = diff_spec == "HEAD"
    unborn_head = is_working_tree and not has_head_commit(repo_root)
    if not unborn_head:
        _validate_diff_spec(repo_root, diff_spec)
    norm_paths = _normalize_pathspecs(paths)

    stat_text = ""
    raw_diff = ""
    staged_unborn: list[str] = []
    if unborn_head:
        diff_args = ["diff", "--cached", "--no-ext-diff", "--no-textconv"]
        stat_proc = _git_cmd(repo_root, *diff_args, "--stat", "--", *norm_paths)
        stat_text = stat_proc.stdout.decode("utf-8", errors="replace").rstrip()
        staged_unborn = _list_git_paths(repo_root, ["ls-files", "-z"], norm_paths)
    else:
        diff_args = ["diff", "--no-ext-diff", "--no-textconv", "HEAD" if is_working_tree else diff_spec]
        stat_proc = _git_cmd(repo_root, *diff_args, "--stat", "--", *norm_paths)
        diff_proc = _git_cmd(repo_root, *diff_args, "--", *norm_paths)
        if diff_proc.returncode != 0:
            err = diff_proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"git {' '.join(diff_args)} failed: {err[:240]}")
        stat_text = stat_proc.stdout.decode("utf-8", errors="replace").rstrip()
        raw_diff = diff_proc.stdout.decode("utf-8", errors="replace")

    untracked = _list_untracked_files(repo_root, norm_paths) if is_working_tree else []
    if not raw_diff.strip() and not staged_unborn and not untracked:
        return {
            "path": None,
            "empty": True,
            "reason": "no_changes",
            "files_total": 0,
            "files_filtered": 0,
            "files_truncated": 0,
            "untracked_count": 0,
            "bytes": 0,
        }

    chunks: list[str] = [f"# Diff Spec: git {' '.join(diff_args)}\n"]
    if stat_text:
        chunks.append("## git diff --stat\n" + stat_text + "\n\n")
    if untracked:
        chunks.append("## Untracked Files\n" + "\n".join(f"- {_safe_display_path(p)}" for p in untracked) + "\n\n")
    chunks.append("## Patch\n")

    files_total = 0
    files_filtered = 0
    files_truncated = 0

    for rel_path, section in _split_diff_sections(raw_diff):
        files_total += 1
        formatted, filtered, truncated = _format_section(
            rel_path, section, keep_build=keep_build, max_file_lines=max_file_lines
        )
        files_filtered += int(filtered)
        files_truncated += int(truncated)
        chunks.append(formatted)

    # On unborn HEAD, diff staged files directly from working tree so post-add edits/deletes are accurate.
    direct_files = [(p, False) for p in staged_unborn] + [(p, True) for p in untracked]
    for rel_path, is_untracked in direct_files:
        files_total += 1
        disp_path = _safe_display_path(rel_path)
        category = classify_filtered_path(disp_path, keep_build=keep_build)
        if category is not None:
            files_filtered += 1
            suffix = " (untracked)" if is_untracked else ""
            chunks.append(f"# [omitted: {category}] {disp_path}{suffix}\n")
            continue
        disk_path = repo_root / rel_path
        if not is_untracked and not disk_path.exists() and not disk_path.is_symlink():
            chunks.append(f"# [staged, deleted in working tree] {disp_path}\n")
            continue
        no_index = _git_cmd(
            repo_root, "diff", "--no-ext-diff", "--no-textconv", "--no-index", "--", os.devnull, rel_path
        )
        text = no_index.stdout.decode("utf-8", errors="replace")
        if not text.strip():
            label = "untracked empty or unreadable" if is_untracked else "staged empty or unreadable"
            chunks.append(f"# [{label}] {disp_path}\n")
            continue
        formatted, filtered, truncated = _format_section(
            disp_path, text, keep_build=keep_build, max_file_lines=max_file_lines
        )
        files_filtered += int(filtered)
        files_truncated += int(truncated)
        chunks.append(formatted)

    payload = "".join(chunks)
    encoded_bytes = payload.encode("utf-8")
    if len(encoded_bytes) > MAX_PATCH_BYTES:
        note = "\n# [truncated: total patch exceeded max byte budget; read source files directly]\n"
        payload = encoded_bytes[: MAX_PATCH_BYTES - len(note.encode("utf-8"))].decode("utf-8", errors="ignore") + note
        encoded_bytes = payload.encode("utf-8")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    safe_io.write_safe_bytes(output_path, encoded_bytes)
    return {
        "path": str(output_path),
        "empty": False,
        "files_total": files_total,
        "files_filtered": files_filtered,
        "files_truncated": files_truncated,
        "untracked_count": len(untracked),
        "bytes": len(encoded_bytes),
    }


def capture_baseline(repo_root: Path) -> dict[str, Any]:
    """Capture workspace git status, refs, and content SHA-256 baseline (strictly read-only)."""
    return baseline_gate.capture_baseline(
        repo_root, git_cmd=_git_cmd, git_cmd_stdin=_git_cmd_stdin, is_git_fn=is_git_repo
    )


def verify_baseline(repo_root: Path, before: dict[str, Any]) -> dict[str, Any]:
    """Verify workspace remained strictly read-only compared to pre-run baseline."""
    return baseline_gate.verify_baseline(repo_root, before, capture_fn=capture_baseline)
