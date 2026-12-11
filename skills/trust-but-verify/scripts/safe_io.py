"""Zero-dependency dir_fd-anchored atomic file I/O and repo-boundary path guards."""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

NOFOLLOW_FLAG = getattr(os, "O_NOFOLLOW", 0)
DIR_OPEN_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW_FLAG


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def validate_outside_repo(raw_path: str | Path, repo_root: Path, label: str) -> Path:
    raw = Path(raw_path).expanduser()
    if raw.is_symlink():
        raise ValueError(f"{label} must not be a symlink: {raw}")
    resolved = raw.resolve()
    repo_res = repo_root.resolve()
    if is_within(resolved, repo_res):
        raise ValueError(f"{label} must not be inside the target repository: {resolved}")
    if is_within(repo_res, resolved):
        raise ValueError(f"{label} must not be an ancestor of the target repository: {resolved}")
    return resolved


def _unlink_fd_quiet(dir_fd: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=dir_fd)
    except OSError:
        pass


def _open_verified_parent_fd(path: Path, *, root_dir: Path | None) -> tuple[int, str]:
    """Validate path parent against root_dir and return an open O_DIRECTORY|O_NOFOLLOW fd."""
    if path.is_symlink():
        raise ValueError(f"refusing to write through symlink: {path}")
    name = path.name
    if not name or name in (".", "..") or "/" in name:
        raise ValueError(f"invalid target filename: {path}")
    parent = path.parent.resolve()
    if root_dir is not None and not is_within(parent, root_dir):
        raise ValueError(f"refusing to write outside work_dir: {path}")
    dir_fd = os.open(str(parent), DIR_OPEN_FLAGS)
    if root_dir is not None and not is_within(parent, root_dir):
        os.close(dir_fd)
        raise ValueError(f"refusing to write outside work_dir: {path}")
    return dir_fd, name


def _reject_symlink_or_hardlink_fd(dir_fd: int, name: str, display_path: Path) -> None:
    try:
        st = os.lstat(name, dir_fd=dir_fd)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"refusing to write through symlink: {display_path}")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"refusing to overwrite non-regular file: {display_path}")
    if st.st_nlink > 1:
        raise ValueError(f"refusing to overwrite hardlinked file: {display_path}")


def write_safe_bytes(path: Path, data: bytes, *, root_dir: Path | None = None, mode: int = 0o600) -> None:
    """Atomically write bytes via dir_fd-anchored O_EXCL temp file + os.replace without truncating inodes."""
    dir_fd, name = _open_verified_parent_fd(path, root_dir=root_dir)
    tmp_name = f".{name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    try:
        _reject_symlink_or_hardlink_fd(dir_fd, name, path)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW_FLAG
        fd = os.open(tmp_name, flags, 0o600, dir_fd=dir_fd)
        try:
            fh = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            _unlink_fd_quiet(dir_fd, tmp_name)
            raise
        try:
            with fh:
                fh.write(data)
                fh.flush()
                if mode != 0o600 and hasattr(os, "fchmod"):
                    os.fchmod(fh.fileno(), mode)
            _reject_symlink_or_hardlink_fd(dir_fd, name, path)
            os.replace(tmp_name, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except BaseException:
            _unlink_fd_quiet(dir_fd, tmp_name)
            raise
    finally:
        os.close(dir_fd)


def write_safe_text(path: Path, text: str, *, root_dir: Path | None = None, mode: int = 0o600) -> None:
    write_safe_bytes(path, text.encode("utf-8"), root_dir=root_dir, mode=mode)


def open_safe_write_text(path: Path, *, root_dir: Path | None = None):
    """Open a brand-new text file anchored to dir_fd without truncating any existing inode."""
    dir_fd, name = _open_verified_parent_fd(path, root_dir=root_dir)
    try:
        _reject_symlink_or_hardlink_fd(dir_fd, name, path)
        _unlink_fd_quiet(dir_fd, name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW_FLAG
        fd = os.open(name, flags, 0o600, dir_fd=dir_fd)
        try:
            return os.fdopen(fd, "w", encoding="utf-8")
        except BaseException:
            os.close(fd)
            _unlink_fd_quiet(dir_fd, name)
            raise
    finally:
        os.close(dir_fd)


def prepare_external_output_file(path: Path, *, root_dir: Path) -> Path:
    """Validate and clear an output path inside root_dir before handing it to an external CLI (-o)."""
    dir_fd, name = _open_verified_parent_fd(path, root_dir=root_dir)
    try:
        _reject_symlink_or_hardlink_fd(dir_fd, name, path)
        _unlink_fd_quiet(dir_fd, name)
    finally:
        os.close(dir_fd)
    return path
