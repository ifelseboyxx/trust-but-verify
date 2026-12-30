"""Regression tests for fail-closed baselines, workdir boundaries, atomic config, and safe I/O."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "trust-but-verify" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_runner
import isolation  # noqa: F401
import process_exec as pexec
import registry
import session_store
import stream_filters
import user_config


def _write_exec(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _init_git(repo: Path) -> None:
    for cmd in (
        ["git", "-C", str(repo), "init", "-b", "main"],
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"],
        ["git", "-C", str(repo), "config", "user.name", "T"],
    ):
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, stdout=subprocess.DEVNULL)


class SessionSecurityRegressionTests(unittest.TestCase):
    def test_run_fails_closed_before_dispatch_on_missing_corrupt_or_mismatched_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_a = root / "repo_a"
            repo_b = root / "repo_b"
            repo_a.mkdir()
            repo_b.mkdir()
            _init_git(repo_a)
            _init_git(repo_b)

            work = Path(tempfile.mkdtemp(prefix="trust-but-verify-failclosed-"))
            try:
                brief = work / "brief.md"
                brief.write_text("# Brief\n", encoding="utf-8")
                jobs = work / "jobs.json"
                jobs.write_text(
                    json.dumps([{"id": "j1", "lenses": ["code-review"], "cli": "grok", "brief_path": str(brief)}]),
                    encoding="utf-8",
                )

                with mock.patch("adapters.run_adapter") as run_mock:
                    # 1. Missing baseline.json -> exit 3, 0 reviewer launches.
                    rc_miss = audit_runner.main(
                        ["run", "--repo", str(repo_a), "--work-dir", str(work), "--jobs", str(jobs)]
                    )
                    self.assertEqual(rc_miss, 3)
                    run_mock.assert_not_called()

                    # 2. Corrupt baseline.json -> exit 3, 0 reviewer launches.
                    (work / "baseline.json").write_text("{bad json", encoding="utf-8")
                    rc_bad = audit_runner.main(
                        ["run", "--repo", str(repo_a), "--work-dir", str(work), "--jobs", str(jobs)]
                    )
                    self.assertEqual(rc_bad, 3)
                    run_mock.assert_not_called()

                    # 3. Baseline with capture_error -> exit 3, 0 reviewer launches.
                    (work / "baseline.json").write_text(
                        json.dumps({"digest": "", "capture_error": "git status failed"}), encoding="utf-8"
                    )
                    rc_err = audit_runner.main(
                        ["run", "--repo", str(repo_a), "--work-dir", str(work), "--jobs", str(jobs)]
                    )
                    self.assertEqual(rc_err, 3)
                    run_mock.assert_not_called()

                    # 4. Missing repo_root or non-SHA256 digest or bad schema -> exit 3, 0 launches.
                    for bad_payload in (
                        {"is_git_repo": True, "head": "", "porcelain": {}, "digest": "a" * 64, "capture_error": ""},
                        {
                            "repo_root": str(repo_a.resolve()),
                            "is_git_repo": True,
                            "head": "",
                            "porcelain": {},
                            "digest": "not-a-sha256",
                            "capture_error": "",
                        },
                        {
                            "repo_root": str(repo_a.resolve()),
                            "is_git_repo": "yes",
                            "head": "",
                            "porcelain": [],
                            "digest": "a" * 64,
                            "capture_error": "",
                        },
                    ):
                        (work / "baseline.json").write_text(json.dumps(bad_payload), encoding="utf-8")
                        rc_schema = audit_runner.main(
                            ["run", "--repo", str(repo_a), "--work-dir", str(work), "--jobs", str(jobs)]
                        )
                        self.assertEqual(rc_schema, 3)
                        run_mock.assert_not_called()

                    # 5. Baseline prepared for repo_b rejected on repo_a -> exit 3.
                    (work / "baseline.json").unlink()
                    self.assertEqual(audit_runner.main(["prepare", "--repo", str(repo_b), "--work-dir", str(work)]), 0)
                    self.assertEqual(stat.S_IMODE((work / "baseline.json").stat().st_mode), 0o400)
                    rc_cross = audit_runner.main(
                        ["run", "--repo", str(repo_a), "--work-dir", str(work), "--jobs", str(jobs)]
                    )
                    self.assertEqual(rc_cross, 3)
                    run_mock.assert_not_called()
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def test_work_dir_rejects_tmpdir_inside_repo_and_ancestor_of_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "outer" / "repo"
            repo.mkdir(parents=True)
            inside = repo / "tmp_inside"
            inside.mkdir()

            with mock.patch("tempfile.gettempdir", return_value=str(inside)):
                with self.assertRaises(ValueError):
                    session_store.create_work_dir(repo)
                self.assertEqual(list(inside.iterdir()), [])

            # Env TMPDIR pointing inside repo must fail BEFORE tempfile.gettempdir() probes it.
            old_tempdir = tempfile.tempdir
            try:
                tempfile.tempdir = None
                with (
                    mock.patch.dict(os.environ, {"TMPDIR": str(inside)}, clear=False),
                    mock.patch("tempfile.gettempdir", side_effect=AssertionError("must not probe TMPDIR inside repo")),
                    self.assertRaises(ValueError),
                ):
                    session_store.create_work_dir(repo)
                self.assertEqual(list(inside.iterdir()), [])
            finally:
                tempfile.tempdir = old_tempdir

            with self.assertRaises(ValueError):
                session_store.validate_outside_repo(root / "outer", repo, "--work-dir")

    def test_atomic_user_config_alias_protection_and_slow_budget_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_cfg = Path(tmp) / "partial.json"
            bad_cfg.write_text(
                json.dumps({"reviewers": {"grok": {"effort": "high"}}, "default_output_language": 42}),
                encoding="utf-8",
            )
            loaded = user_config.load_user_config(bad_cfg)
            self.assertFalse(loaded["loaded"])
            self.assertIn("default_output_language", loaded["error"])
            self.assertEqual(loaded["reviewers"], {})
            self.assertEqual(registry.resolve_effort("grok", "", "", loaded), ("", ""))

            hijack = Path(tmp) / "hijack.json"
            hijack.write_text(json.dumps({"aliases": {"grok": "claude"}}), encoding="utf-8")
            bad_alias = user_config.load_user_config(hijack)
            self.assertFalse(bad_alias["loaded"])
            self.assertIn("built-in reviewer name", bad_alias["error"])

            # Slow reviewer budget stays capped at 2 even if config asks for 3.
            slow_cfg = Path(tmp) / "slow.json"
            slow_cfg.write_text(
                json.dumps(
                    {"reviewers": {"kimi": {"lens_budget": 3}, "codex": {"allow_nested_sandbox_fallback": True}}}
                ),
                encoding="utf-8",
            )
            ok_cfg = user_config.load_user_config(slow_cfg)
            self.assertTrue(ok_cfg["loaded"])
            self.assertEqual(registry.lens_budget_for("kimi", "", ok_cfg), 2)
            self.assertTrue(ok_cfg["reviewers"]["codex"]["allow_nested_sandbox_fallback"])

            # resolve_binary never double-expands user aliases.
            self.assertIsNone(registry.resolve_binary("custom_alias", {"aliases": {"custom_alias": "codex"}}))

    def test_hardlink_protection_no_double_close_fd_removal_and_eof_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            work.mkdir()
            victim = root / "victim.txt"
            victim.write_text("original", encoding="utf-8")
            hardlink = work / "linked.txt"
            os.link(victim, hardlink)

            # 1. write_safe_bytes & open_safe_write_text refuse hardlinked targets without truncating victim.
            with self.assertRaises(ValueError):
                session_store.write_safe_bytes(hardlink, b"overwritten", root_dir=work)
            with self.assertRaises(ValueError):
                session_store.open_safe_write_text(hardlink, root_dir=work)
            self.assertEqual(victim.read_text(encoding="utf-8"), "original")

            # 2. Failed write after os.fdopen never double-closes fd and leaves no stray temp file.
            target = work / "fail.txt"
            real_close = os.close
            closed_fds: list[int] = []

            def _track_close(fd: int) -> None:
                closed_fds.append(fd)
                real_close(fd)

            class _BrokenFile:
                def __init__(self, inner) -> None:
                    self._inner = inner

                def __enter__(self):
                    return self

                def __exit__(self, *exc) -> None:
                    self._inner.close()

                def write(self, _data: bytes) -> int:
                    raise OSError("simulated disk full")

            real_fdopen = os.fdopen
            file_fds: list[int] = []

            def _wrapped_fdopen(fd: int, *a, **kw):
                file_fds.append(fd)
                return _BrokenFile(real_fdopen(fd, *a, **kw))

            with (
                mock.patch("os.fdopen", side_effect=_wrapped_fdopen),
                mock.patch("os.close", side_effect=_track_close),
                self.assertRaises(OSError),
            ):
                session_store.write_safe_bytes(target, b"payload", root_dir=work)
            self.assertEqual(len(file_fds), 1)
            self.assertNotIn(file_fds[0], closed_fds)
            self.assertEqual(len(closed_fds), len(set(closed_fds)))
            self.assertFalse(target.exists())
            self.assertEqual([p.name for p in work.iterdir()], ["linked.txt"])

            # 3. dir_fd-anchored safe_remove_work_dir removes read-only baseline + nested subdirs without shutil.rmtree.
            owned = Path(tempfile.mkdtemp(prefix="trust-but-verify-fdrm-"))
            try:
                session_store.write_owner_marker(owned, root)
                session_store.write_safe_text(owned / "baseline.json", "{}", root_dir=owned, mode=0o400)
                sub = owned / "nested"
                sub.mkdir()
                (sub / "f.txt").write_text("hi", encoding="utf-8")
                (sub / "s.lnk").symlink_to(victim)
                with mock.patch("shutil.rmtree", side_effect=AssertionError("must not call shutil.rmtree")):
                    self.assertTrue(session_store.safe_remove_work_dir(owned, expected_repo_root=root))
                self.assertFalse(owned.exists())
                self.assertEqual(victim.read_text(encoding="utf-8"), "original")
            finally:
                shutil.rmtree(owned, ignore_errors=True)

            # 4. Child closing stdout/stderr before finishing exits cleanly (not killed with SIGTERM).
            marker = root / "finished.txt"
            early_eof = _write_exec(
                root / "early_eof",
                f"""
import json, pathlib, sys, time
print(json.dumps({{"role": "assistant", "content": "done"}}), flush=True)
sys.stdout.close()
sys.stderr.close()
time.sleep(0.15)
pathlib.Path({str(marker)!r}).write_text("ok", encoding="utf-8")
""",
            )
            rc1, out1, _err1, to1 = pexec.run_capture(
                [str(early_eof)], cwd=root, env=pexec.build_child_env(), stdin_text=None, timeout_sec=5.0
            )
            self.assertEqual(rc1, 0)
            self.assertFalse(to1)
            self.assertIn("done", out1)
            self.assertEqual(marker.read_text(encoding="utf-8"), "ok")
            marker.unlink()

            stream_out = work / "eof.jsonl"
            rc2, _err2, to2 = pexec.run_stream_jsonl(
                [str(early_eof)],
                cwd=root,
                env=pexec.build_child_env(),
                out_jsonl=stream_out,
                timeout_sec=5.0,
                transform=stream_filters.strip_kimi_line,
                root_dir=work,
            )
            self.assertEqual(rc2, 0)
            self.assertFalse(to2)
            self.assertEqual(marker.read_text(encoding="utf-8"), "ok")


if __name__ == "__main__":
    unittest.main()
