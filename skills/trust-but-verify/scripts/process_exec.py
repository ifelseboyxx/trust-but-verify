"""Subprocess execution, signal termination, and sandbox probes."""

from __future__ import annotations

import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable

import parsers
import progress
import session_store
import workspace

HOST_SESSION_ENV_VARS: tuple[str, ...] = (
    "ANTIGRAVITY_AGENT",
    "ANTIGRAVITY_CONVERSATION_ID",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CODEX_THREAD_ID",
    "CODEX_CI",
    "CODEX_SANDBOX",
)
ALWAYS_STRIP_SECRET_VARS: tuple[str, ...] = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GITLAB_TOKEN",
    "NPM_TOKEN",
    "PYPI_TOKEN",
    "DOCKER_PASSWORD",
)
GIT_DANGEROUS_ENV_VARS = workspace.GIT_DANGEROUS_ENV_VARS

CLI_PROVIDER_SECRET_VARS: dict[str, tuple[str, ...]] = {
    "codex": ("OPENAI_API_KEY",),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"),
    "codebuddy": ("CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN"),
    "traecli": ("TRAECLI_PERSONAL_ACCESS_TOKEN",),
    "kimi": ("KIMI_API_KEY", "MOONSHOT_API_KEY"),
    "agy": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "mcode": ("MINIMAX_API_KEY",),
    "grok": ("XAI_API_KEY", "GROK_API_KEY"),
}

EXTRA_BIN_DIRS: tuple[str, ...] = ("~/.minimax-code/bin", "~/.grok/bin")
MAX_CAPTURE_BYTES = 16 * 1024 * 1024
MAX_STREAM_LINE_BYTES = 2 * 1024 * 1024
MAX_STREAM_TOTAL_BYTES = 16 * 1024 * 1024
MAX_STDERR_BYTES = 16 * 1024
_STDERR_TRUNC_MARKER = b"\n...[stderr truncated]...\n"
_STDERR_HEAD_CAP = MAX_STDERR_BYTES // 2
_STDERR_TAIL_CAP = MAX_STDERR_BYTES - _STDERR_HEAD_CAP - len(_STDERR_TRUNC_MARKER)

CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)\s*[:=]\s*[\"']?)[^\s\"',;]{6,}"),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{12,}|gh[pou]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|AKIA[0-9A-Z]{16})\b"),
)


def sanitize_log_text(text: str) -> str:
    return CONTROL_CHARS_RE.sub(" ", parsers.strip_ansi(text))


def redact_secrets(text: str) -> str:
    cleaned = sanitize_log_text(text)
    cleaned = SECRET_PATTERNS[0].sub(r"\1[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[1].sub(r"\1[REDACTED]", cleaned)
    cleaned = SECRET_PATTERNS[2].sub("[REDACTED]", cleaned)
    return cleaned


def append_stderr_anomaly(parsed: dict[str, Any], stderr: str) -> None:
    if parsed.get("status") == "failed" and stderr.strip():
        parsed.setdefault("anomalies", []).append(redact_secrets(stderr).strip()[-200:])


def read_bounded_text(path: Path, max_bytes: int = MAX_CAPTURE_BYTES) -> tuple[str, bool]:
    if not path.is_file() or path.is_symlink():
        return "", False
    with path.open("rb") as fh:
        data = fh.read(max_bytes + 1)
    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]
    return data.decode("utf-8", errors="replace"), truncated


def build_child_env(
    extra_env: dict[str, str] | None = None,
    *,
    target_cli: str = "",
) -> dict[str, str]:
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    for var in HOST_SESSION_ENV_VARS + ALWAYS_STRIP_SECRET_VARS + GIT_DANGEROUS_ENV_VARS:
        env.pop(var, None)
    for key in [k for k in env if k.startswith("AWS_")]:
        env.pop(key, None)
    # Multi-provider router (opencode) keeps provider keys; single-vendor CLIs strip peers.
    if target_cli != "opencode":
        for cli_name, vars_tuple in CLI_PROVIDER_SECRET_VARS.items():
            if cli_name != target_cli:
                for var in vars_tuple:
                    env.pop(var, None)
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p and os.path.isabs(p)]
    for raw_dir in reversed(EXTRA_BIN_DIRS):
        expanded = os.path.abspath(os.path.expanduser(raw_dir))
        if os.path.isdir(expanded) and expanded not in path_parts:
            path_parts.insert(0, expanded)
    env["PATH"] = os.pathsep.join(path_parts)
    return env


def _signal_group(proc: subprocess.Popen[Any], sig: int) -> None:
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        if proc.poll() is None:
            with suppress(OSError):
                proc.send_signal(sig)


def terminate_proc(proc: subprocess.Popen[Any], sig: int = signal.SIGTERM, grace_sec: float = 5.0) -> None:
    _signal_group(proc, sig)
    if proc.poll() is None:
        with suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=grace_sec)
    _signal_group(proc, signal.SIGKILL)
    if proc.poll() is None:
        with suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=3.0)


def _close_pipes(proc: subprocess.Popen[Any]) -> None:
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            with suppress(OSError, ValueError):
                pipe.close()


def _feed_stdin(pipe: Any, data: bytes) -> None:
    try:
        with suppress(OSError, ValueError):
            pipe.write(data)
            pipe.flush()
    finally:
        with suppress(OSError, ValueError):
            pipe.close()


class Cancelled(Exception):
    """The runner received a cancellation for this Batch."""


cancel_fd: ContextVar[int | None] = ContextVar("cancel_fd", default=None)


def check_cancelled() -> None:
    fd = cancel_fd.get()
    if fd is None:
        return
    try:
        if os.read(fd, 1):
            raise Cancelled()
    except BlockingIOError:
        return


def _wait_after_eof(proc: subprocess.Popen[Any], deadline: float, timed_out: bool) -> bool:
    while not timed_out and proc.poll() is None:
        check_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        try:
            proc.wait(timeout=min(remaining, 0.5))
        except subprocess.TimeoutExpired:
            continue
    return timed_out


def _cleanup_proc(
    proc: subprocess.Popen[Any], sel: selectors.BaseSelector, *, timeout_sig: int, grace_sec: float
) -> None:
    sel.close()
    if proc.poll() is None:
        terminate_proc(proc, sig=timeout_sig, grace_sec=grace_sec)
    else:
        _signal_group(proc, signal.SIGKILL)
    _close_pipes(proc)
    if proc.poll() is None:
        with suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=3.0)


def _spawn_with_selector(
    cmd: list[str], *, cwd: Path, env: dict[str, str], stdin_pipe: bool
) -> tuple[subprocess.Popen[Any], selectors.BaseSelector]:
    check_cancelled()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.PIPE if stdin_pipe else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    sel = selectors.DefaultSelector()
    try:
        assert proc.stdout is not None and proc.stderr is not None
        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)
        sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
        sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
    except BaseException:
        _cleanup_proc(proc, sel, timeout_sig=signal.SIGTERM, grace_sec=1.0)
        raise
    return proc, sel


def _append_stderr(state: list[Any], chunk: bytes) -> None:
    """Keep bounded head + tail stderr windows so Codex headers and trailing errors both survive."""
    head, tail = state[0], state[1]
    rem = _STDERR_HEAD_CAP - len(head)
    if rem > 0:
        head.extend(chunk[:rem])
        chunk = chunk[rem:]
    if not chunk:
        return
    tail.extend(chunk)
    if len(tail) > _STDERR_TAIL_CAP:
        del tail[:-_STDERR_TAIL_CAP]
        state[2] = True


def _decode_stderr(state: list[Any]) -> str:
    head, tail, truncated = state[0], state[1], state[2]
    raw = (bytes(head) + _STDERR_TRUNC_MARKER + bytes(tail)) if truncated else (bytes(head) + bytes(tail))
    return raw.decode("utf-8", errors="replace")


def _drain_process(
    proc: subprocess.Popen[Any],
    sel: selectors.BaseSelector,
    *,
    deadline: float,
    timeout_sig: int,
    grace_sec: float,
    on_stdout: Callable[[bytes], None],
    stderr_state: list[Any],
    phase: str,
    on_eof: Callable[[], None] | None = None,
) -> bool:
    """Shared non-blocking selector loop, EOF wait, and process-group cleanup."""
    timed_out = False
    exited_at: float | None = None
    sigterm_sent = False
    grandchild_grace = min(grace_sec, 2.0)
    try:
        progress.notify(phase)
        while sel.get_map():
            check_cancelled()
            now = time.monotonic()
            remaining = deadline - now
            if remaining <= 0:
                timed_out = True
                break
            if proc.poll() is not None:
                if exited_at is None:
                    exited_at = now
                elif now - exited_at >= grandchild_grace:
                    _signal_group(proc, signal.SIGKILL)
                    break
            wait_for = min(0.5, remaining)
            if exited_at is not None:
                wait_for = min(wait_for, max(0.05, grandchild_grace - (now - exited_at)))
            events = sel.select(timeout=wait_for)
            if not events:
                if proc.poll() is not None and not sigterm_sent:
                    if exited_at is None:
                        exited_at = time.monotonic()
                    sigterm_sent = True
                    _signal_group(proc, signal.SIGTERM)
                continue
            for key, _ in events:
                stream = key.fileobj
                try:
                    chunk = os.read(stream.fileno(), 65536)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    sel.unregister(stream)
                    with suppress(OSError):
                        stream.close()
                    continue
                if key.data == "stdout":
                    on_stdout(chunk)
                else:
                    _append_stderr(stderr_state, chunk)
        if on_eof is not None:
            on_eof()
        timed_out = _wait_after_eof(proc, deadline, timed_out)
    finally:
        _cleanup_proc(proc, sel, timeout_sig=timeout_sig, grace_sec=grace_sec)
    return timed_out


def run_capture(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdin_text: str | None,
    timeout_sec: float,
    timeout_sig: int = signal.SIGTERM,
    grace_sec: float = 5.0,
    phase: str = "",
    max_stdout_bytes: int = MAX_CAPTURE_BYTES,
    truncated_out: list[bool] | None = None,
) -> tuple[int, str, str, bool]:
    """Run CLI with bounded stdout/stderr buffers and strict wall-clock timeout."""
    stdin_bytes = stdin_text.encode("utf-8", errors="replace") if stdin_text is not None else None
    proc, sel = _spawn_with_selector(cmd, cwd=cwd, env=env, stdin_pipe=stdin_bytes is not None)
    if stdin_bytes is not None and proc.stdin is not None:
        try:
            threading.Thread(target=_feed_stdin, args=(proc.stdin, stdin_bytes), daemon=True).start()
        except BaseException:
            _cleanup_proc(proc, sel, timeout_sig=timeout_sig, grace_sec=1.0)
            raise
    stdout_buf = bytearray()
    stderr_state: list[Any] = [bytearray(), bytearray(), False]
    stdout_truncated = False

    def _on_stdout(chunk: bytes) -> None:
        nonlocal stdout_truncated
        space = max_stdout_bytes - len(stdout_buf)
        if space > 0:
            stdout_buf.extend(chunk[:space])
        if len(chunk) > space:
            stdout_truncated = True

    timed_out = _drain_process(
        proc,
        sel,
        phase=phase,
        deadline=time.monotonic() + timeout_sec,
        timeout_sig=timeout_sig,
        grace_sec=grace_sec,
        on_stdout=_on_stdout,
        stderr_state=stderr_state,
    )
    if stdout_truncated and truncated_out is not None:
        truncated_out.append(True)
    rc = 124 if timed_out else (proc.returncode if proc.returncode is not None else 1)
    return rc, stdout_buf.decode("utf-8", errors="replace"), _decode_stderr(stderr_state), timed_out


def run_stream_jsonl(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    out_jsonl: Path,
    timeout_sec: float,
    phase: str = "running",
    transform: Callable[[str], str | None],
    truncated_out: list[bool] | None = None,
    root_dir: Path | None = None,
) -> tuple[int, str, bool]:
    """Run CLI with non-blocking stdout/stderr, bounded buffers, and strict wall-clock timeout."""
    stdout_buf = bytearray()
    stderr_state: list[Any] = [bytearray(), bytearray(), False]
    written_bytes = 0
    was_truncated = False
    dropping_overlong = False

    def _emit_line(raw_bytes: bytes, writer: Any) -> None:
        nonlocal written_bytes, was_truncated
        if written_bytes >= MAX_STREAM_TOTAL_BYTES or len(raw_bytes) > MAX_STREAM_LINE_BYTES:
            was_truncated = True
            return
        stripped = transform(raw_bytes.decode("utf-8", errors="replace"))
        if stripped is not None:
            encoded = stripped + "\n"
            written_bytes += len(encoded.encode("utf-8", errors="replace"))
            if written_bytes <= MAX_STREAM_TOTAL_BYTES:
                writer.write(encoded)
                writer.flush()
            else:
                was_truncated = True

    with session_store.open_safe_write_text(out_jsonl, root_dir=root_dir or out_jsonl.parent) as writer:
        proc, sel = _spawn_with_selector(cmd, cwd=cwd, env=env, stdin_pipe=False)

        def _on_stdout(chunk: bytes) -> None:
            nonlocal was_truncated, dropping_overlong
            stdout_buf.extend(chunk)
            while True:
                nl = stdout_buf.find(b"\n")
                if dropping_overlong:
                    if nl == -1:
                        stdout_buf.clear()
                        break
                    del stdout_buf[: nl + 1]
                    dropping_overlong = False
                    continue
                if nl == -1:
                    if len(stdout_buf) > MAX_STREAM_LINE_BYTES:
                        stdout_buf.clear()
                        was_truncated = True
                        dropping_overlong = True
                    break
                line_bytes = bytes(stdout_buf[:nl])
                del stdout_buf[: nl + 1]
                _emit_line(line_bytes, writer)

        def _on_eof() -> None:
            if stdout_buf and not dropping_overlong:
                _emit_line(bytes(stdout_buf), writer)

        timed_out = _drain_process(
            proc,
            sel,
            phase=phase,
            deadline=time.monotonic() + timeout_sec,
            timeout_sig=signal.SIGTERM,
            grace_sec=5.0,
            on_stdout=_on_stdout,
            stderr_state=stderr_state,
            on_eof=_on_eof,
        )
    if was_truncated and truncated_out is not None:
        truncated_out.append(True)
    rc = 124 if timed_out else (proc.returncode if proc.returncode is not None else 1)
    return rc, _decode_stderr(stderr_state), timed_out


def run_bounded_probe(
    cmd: list[str], *, timeout_sec: float = 10.0, env: dict[str, str] | None = None, max_bytes: int = 256 * 1024
) -> tuple[int, str, str, bool]:
    """Run a short read-only probe command with strict timeout and byte caps."""
    try:
        return run_capture(
            cmd,
            cwd=Path.cwd(),
            env=env if env is not None else build_child_env(),
            stdin_text=None,
            timeout_sec=timeout_sec,
            max_stdout_bytes=max_bytes,
        )
    except OSError:
        return 127, "", "", False


def get_cli_version(binary: str) -> str:
    rc, stdout, stderr, timed_out = run_bounded_probe([binary, "--version"], timeout_sec=10.0)
    if timed_out or rc != 0:
        return ""
    out = (stdout or stderr or "").strip().splitlines()
    return redact_secrets(out[0]).strip() if out else ""


def probe_exec_sandbox(cli: str, binary: str) -> tuple[str, bool]:
    """Probe shell sandbox availability -> ('read-only'|'blocked'|'unknown', is_blocked)."""
    env = build_child_env(target_cli=cli)
    true_bin = shutil.which("true", path=env["PATH"]) or (
        "/bin/true" if os.path.exists("/bin/true") else "/usr/bin/true"
    )
    cmd = [binary, "sandbox"]
    if cli == "traecli":
        platform = "macos" if sys.platform == "darwin" else "linux"
        cmd += [platform, "-c", 'sandbox_mode="read-only"']
    rc, stdout, stderr, timed_out = run_bounded_probe([*cmd, "--", true_bin], timeout_sec=10.0, env=env)
    if timed_out or rc == 127:
        return "unknown", False
    if rc == 0:
        return "read-only", False
    return ("blocked", True) if parsers.SANDBOX_INIT_RE.search(stdout + "\n" + stderr) else ("unknown", False)
