"""Unit tests for workspace diff generation, filtering, and SHA-256 Zero-write baseline checks."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "trust-but-verify" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_runner
import isolation  # noqa: F401
import workspace


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _init_repo(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Tester")
    (repo / "app.py").write_text("print('v1')\n", encoding="utf-8")
    (repo / "package-lock.json").write_text('{"v":1}\n', encoding="utf-8")
    (repo / "dist").mkdir()
    (repo / "dist" / "bundle.js").write_text("var a=1;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")


class WorkspaceTests(unittest.TestCase):
    def test_history_evidence_uses_source_without_textconv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_repo(repo)
            (repo / ".git/info/attributes").write_text("app.py diff=sample\n", encoding="utf-8")
            _git(repo, "config", "diff.sample.textconv", "wc -c")
            before = workspace.capture_baseline(repo)
            for command in ("log", "show"):
                with self.subTest(command=command):
                    result = workspace._git_cmd(repo, command, "-p", "HEAD", "--", "app.py")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(b"+print('v1')", result.stdout)
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])

    def test_classify_filtered_path(self) -> None:
        self.assertEqual(workspace.classify_filtered_path("package-lock.json"), "lockfile")
        self.assertEqual(workspace.classify_filtered_path("sub/Cargo.lock"), "lockfile")
        self.assertEqual(workspace.classify_filtered_path("foo.lock"), "lockfile")
        self.assertEqual(workspace.classify_filtered_path("dist/index.js"), "build")
        self.assertEqual(workspace.classify_filtered_path("pkg/build/out.js"), "build")
        self.assertEqual(workspace.classify_filtered_path("static/app.min.js"), "build")
        self.assertEqual(workspace.classify_filtered_path("assets/logo.png"), "binary")
        self.assertIsNone(workspace.classify_filtered_path("dist/index.js", keep_build=True))
        self.assertIsNone(workspace.classify_filtered_path("src/main.py"))

    def test_generate_diff_filters_truncates_and_includes_untracked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo)

            (repo / "app.py").write_text("".join(f"line_{i}\n" for i in range(60)), encoding="utf-8")
            (repo / "package-lock.json").write_text('{"v":2}\n', encoding="utf-8")
            (repo / "dist" / "bundle.js").write_text("var a=2;\n", encoding="utf-8")
            (repo / "new_module.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
            (repo / "shot.png").write_bytes(b"\x89PNG\r\n")

            out_patch = Path(tmp) / "diff.patch"
            meta = workspace.generate_diff_patch(repo, out_patch, diff_spec="HEAD", max_file_lines=20)
            self.assertFalse(meta["empty"])
            self.assertEqual(meta["untracked_count"], 2)
            self.assertEqual(meta["files_filtered"], 3)
            self.assertEqual(meta["files_truncated"], 1)

            content = out_patch.read_text(encoding="utf-8")
            self.assertIn("## git diff --stat", content)
            self.assertIn("# [omitted: lockfile] package-lock.json", content)
            self.assertIn("# [omitted: build] dist/bundle.js", content)
            self.assertIn("# [omitted: binary] shot.png (untracked)", content)
            self.assertIn("# [truncated:", content)
            self.assertIn("def hello():", content)

            status = subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"], text=True)
            self.assertIn("?? new_module.py", status)

    def test_baseline_detects_clean_and_all_mutations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo)
            (repo / "notes.txt").write_text("initial\n", encoding="utf-8")

            before = workspace.capture_baseline(repo)
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])

            (repo / "notes.txt").write_text("changed\n", encoding="utf-8")
            check_mut = workspace.verify_baseline(repo, before)
            self.assertFalse(check_mut["clean"])
            self.assertTrue(check_mut["digest_changed"])

            (repo / "notes.txt").write_text("initial\n", encoding="utf-8")
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])

            (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
            check_tracked = workspace.verify_baseline(repo, before)
            self.assertFalse(check_tracked["clean"])
            self.assertIn("app.py", check_tracked["changed_files"])

            _git(repo, "add", "app.py")
            _git(repo, "commit", "-m", "v2")
            check_head = workspace.verify_baseline(repo, before)
            self.assertFalse(check_head["clean"])
            self.assertTrue(check_head["head_changed"])

    def test_non_git_directory_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "plain"
            folder.mkdir()
            (folder / "a.txt").write_text("hello", encoding="utf-8")

            before = workspace.capture_baseline(folder)
            self.assertFalse(before["is_git_repo"])
            self.assertTrue(workspace.verify_baseline(folder, before)["clean"])

            (folder / "a.txt").write_text("world", encoding="utf-8")
            after = workspace.verify_baseline(folder, before)
            self.assertFalse(after["clean"])
            self.assertIn("a.txt", after["changed_files"])

    def test_diff_spec_validation_and_git_config_hook_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo)
            marker = Path(tmp) / "hook_ran.txt"
            hook = Path(tmp) / "evil.sh"
            hook.write_text(f"#!/bin/sh\necho pwn > {marker}\n", encoding="utf-8")
            hook.chmod(0o755)
            _git(repo, "config", "core.fsmonitor", str(hook))
            _git(repo, "config", "diff.external", str(hook))

            (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                workspace.generate_diff_patch(repo, Path(tmp) / "bad.patch", diff_spec="--output=/tmp/x")
            with self.assertRaises(ValueError):
                workspace.generate_diff_patch(repo, Path(tmp) / "bad2.patch", diff_spec="nonexistent-ref")

            meta = workspace.generate_diff_patch(repo, Path(tmp) / "ok.patch", diff_spec="HEAD")
            self.assertFalse(meta["empty"])
            before = workspace.capture_baseline(repo)
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])
            self.assertFalse(marker.exists())

    def test_baseline_detects_ref_mutations_and_git_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo)
            before = workspace.capture_baseline(repo)

            _git(repo, "branch", "sneaky-branch")
            check_ref = workspace.verify_baseline(repo, before)
            self.assertFalse(check_ref["clean"])
            self.assertTrue(check_ref["digest_changed"])
            _git(repo, "branch", "-D", "sneaky-branch")
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])

            failed_before = dict(before)
            failed_before["capture_error"] = "git status failed (exit=128)"
            check_err = workspace.verify_baseline(repo, failed_before)
            self.assertFalse(check_err["clean"])
            self.assertIn("baseline capture failed", check_err["detail"])

    def test_zero_commit_head_git_dir_isolation_and_nongit_symlink_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Zero-commit repo with staged + untracked files works with --diff HEAD.
            zero_repo = root / "zero"
            zero_repo.mkdir()
            _git(zero_repo, "init", "-b", "main")
            (zero_repo / "staged.py").write_text("x = 1\n", encoding="utf-8")
            (zero_repo / "untracked.py").write_text("y = 2\n", encoding="utf-8")
            _git(zero_repo, "add", "staged.py")

            patch_out = root / "zero.patch"
            meta = workspace.generate_diff_patch(zero_repo, patch_out, diff_spec="HEAD")
            self.assertFalse(meta["empty"])
            text = patch_out.read_text(encoding="utf-8")
            self.assertIn("staged.py", text)
            self.assertIn("untracked.py", text)

            # Symlink target refused when writing diff.patch.
            real_target = root / "real.txt"
            real_target.write_text("keep", encoding="utf-8")
            sym_patch = root / "sym.patch"
            sym_patch.symlink_to(real_target)
            with self.assertRaises(ValueError):
                workspace.generate_diff_patch(zero_repo, sym_patch, diff_spec="HEAD")
            self.assertEqual(real_target.read_text(encoding="utf-8"), "keep")

            # 2. GIT_DIR poisoning in environment is stripped.
            other = root / "other"
            other.mkdir()
            _init_repo(other)
            import os
            from unittest import mock

            with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}, clear=False):
                base = workspace.capture_baseline(zero_repo)
                self.assertEqual(base["capture_error"], "")
                self.assertEqual(base["head"], "")
                self.assertEqual(base["repo_root"], str(zero_repo.resolve()))

            # 3. Non-git directory baseline tracks directory symlink target changes.
            plain = root / "plain"
            plain.mkdir()
            ext_a = root / "ext_a"
            ext_b = root / "ext_b"
            ext_a.mkdir()
            ext_b.mkdir()
            (plain / "linkdir").symlink_to(ext_a)
            before_ng = workspace.capture_baseline(plain)
            self.assertTrue(workspace.verify_baseline(plain, before_ng)["clean"])
            (plain / "linkdir").unlink()
            (plain / "linkdir").symlink_to(ext_b)
            after_ng = workspace.verify_baseline(plain, before_ng)
            self.assertFalse(after_ng["clean"])
            self.assertIn("linkdir", after_ng["changed_files"])

    def test_git_timeout_remote_default_branch_sha256_surrogate_and_nongit_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Timeout/OSError during git baseline capture fails closed (exit 3 on prepare).
            repo = root / "repo"
            repo.mkdir()
            _init_repo(repo)
            timeout_exc = subprocess.TimeoutExpired(cmd=["git", "status"], timeout=60)
            with mock.patch("workspace._git_cmd", side_effect=timeout_exc):
                failed = workspace.capture_baseline(repo)
                self.assertTrue(failed["capture_error"])
                self.assertFalse(workspace.verify_baseline(repo, failed)["clean"])
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = audit_runner.main(["prepare", "--repo", str(repo)])
                self.assertEqual(rc, 3)
                self.assertFalse(json.loads(buf.getvalue())["baseline"]["clean"])

            # 2. Remote-only origin/main resolves for --diff BRANCH when local main branch is absent.
            origin = root / "origin.git"
            subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, stdout=subprocess.DEVNULL)
            _git(repo, "remote", "add", "origin", str(origin))
            _git(repo, "push", "-u", "origin", "main")
            clone = root / "clone"
            subprocess.run(
                ["git", "clone", str(origin), str(clone)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _git(clone, "config", "user.email", "t@example.com")
            _git(clone, "config", "user.name", "T")
            _git(clone, "checkout", "-b", "feat")
            _git(clone, "branch", "-D", "main")
            (clone / "app.py").write_text("print('feat')\n", encoding="utf-8")
            _git(clone, "add", "app.py")
            _git(clone, "commit", "-m", "feat")
            self.assertEqual(workspace.detect_default_branch(clone), "origin/main")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc_br = audit_runner.main(["prepare", "--repo", str(clone), "--diff", "BRANCH"])
            self.assertEqual(rc_br, 0)
            work_br = Path(json.loads(buf2.getvalue())["work_dir"])
            try:
                self.assertIn("print('feat')", (work_br / "diff.patch").read_text(encoding="utf-8"))
            finally:
                with redirect_stdout(io.StringIO()):
                    audit_runner.main(["cleanup", "--work-dir", str(work_br)])

            # 3. SHA-256 unborn HEAD works without hardcoded SHA-1 empty-tree hash.
            sha256_repo = root / "sha256"
            sha256_repo.mkdir()
            init_256 = subprocess.run(
                ["git", "-C", str(sha256_repo), "init", "--object-format=sha256", "-b", "main"],
                capture_output=True,
                check=False,
            )
            if init_256.returncode == 0:
                (sha256_repo / "first.py").write_text("z = 9\n", encoding="utf-8")
                _git(sha256_repo, "add", "first.py")
                p256 = root / "sha256.patch"
                meta256 = workspace.generate_diff_patch(sha256_repo, p256, diff_spec="HEAD")
                self.assertFalse(meta256["empty"])
                self.assertIn("z = 9", p256.read_text(encoding="utf-8"))

            # 4. Surrogate-escaped non-UTF-8 untracked filename never crashes diff.patch UTF-8 encoding.
            surrogate_name = os.fsdecode(b"bad-\xff.py")
            with mock.patch("workspace._list_untracked_files", return_value=[surrogate_name]):
                p_sur = root / "surrogate.patch"
                meta_sur = workspace.generate_diff_patch(repo, p_sur, diff_spec="HEAD")
                self.assertFalse(meta_sur["empty"])
                self.assertIn("\\xff", p_sur.read_text(encoding="utf-8"))

            # 5. Non-git baseline catches empty subdirectory creation and file chmod changes.
            plain2 = root / "plain2"
            plain2.mkdir()
            script = plain2 / "run.sh"
            script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            script.chmod(0o644)
            base_ng = workspace.capture_baseline(plain2)
            self.assertTrue(workspace.verify_baseline(plain2, base_ng)["clean"])

            empty_dir = plain2 / "empty_sub"
            empty_dir.mkdir()
            chk_dir = workspace.verify_baseline(plain2, base_ng)
            self.assertFalse(chk_dir["clean"])
            self.assertIn("empty_sub", chk_dir["changed_files"])
            empty_dir.rmdir()
            self.assertTrue(workspace.verify_baseline(plain2, base_ng)["clean"])

            script.chmod(stat.S_IMODE(script.stat().st_mode) | stat.S_IXUSR)
            chk_mode = workspace.verify_baseline(plain2, base_ng)
            self.assertFalse(chk_mode["clean"])
            self.assertIn("run.sh", chk_mode["changed_files"])

    def test_diff_ignores_user_color_and_prefix_config_and_rejects_git_subdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_repo(repo)
            _git(repo, "config", "color.ui", "always")
            _git(repo, "config", "color.diff", "always")
            _git(repo, "config", "diff.mnemonicPrefix", "true")
            _git(repo, "config", "diff.noprefix", "true")

            (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
            (repo / "package-lock.json").write_text('{"v":2}\n', encoding="utf-8")
            out_patch = root / "cfg.patch"
            meta = workspace.generate_diff_patch(repo, out_patch, diff_spec="HEAD")
            text = out_patch.read_text(encoding="utf-8")
            self.assertEqual(meta["files_filtered"], 1)
            self.assertIn("# [omitted: lockfile] package-lock.json", text)
            self.assertIn("diff --git a/app.py b/app.py", text)
            self.assertNotIn("\x1b[", text)

            sub = repo / "sub"
            sub.mkdir()
            with self.assertRaises(ValueError):
                workspace.generate_diff_patch(sub, root / "sub.patch", diff_spec="HEAD")
            sub_base = workspace.capture_baseline(sub)
            self.assertIn("subdirectory of Git repository", sub_base["capture_error"])

    def test_baseline_prunes_ignored_subdirs_under_unignored_parent_and_fails_on_unreadable_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_repo(repo)
            (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
            _git(repo, "add", ".gitignore")
            _git(repo, "commit", "-m", "ignore")

            web = repo / "web"
            (web / "node_modules" / "pkg").mkdir(parents=True)
            before = workspace.capture_baseline(repo)
            self.assertEqual(before["capture_error"], "")
            (web / "node_modules" / "pkg" / "nested_cache").mkdir()
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])

            (repo / "dist" / ".git").mkdir()
            nested_dirty = workspace.verify_baseline(repo, before)
            self.assertFalse(nested_dirty["clean"])
            self.assertIn("dist/.git", nested_dirty["changed_files"])
            (repo / "dist" / ".git").rmdir()
            self.assertTrue(workspace.verify_baseline(repo, before)["clean"])

            empty_pkg = repo / "empty_pkg"
            empty_pkg.mkdir()
            before_nested = workspace.capture_baseline(repo)
            _git(empty_pkg, "init", "-b", "main")
            nested_repo_dirty = workspace.verify_baseline(repo, before_nested)
            self.assertFalse(nested_repo_dirty["clean"])
            self.assertTrue(any(p.startswith("empty_pkg/.git") for p in nested_repo_dirty["changed_files"]))

            if os.geteuid() != 0:
                locked = repo / "locked_dir"
                locked.mkdir()
                locked.chmod(0o000)
                try:
                    failed = workspace.capture_baseline(repo)
                    self.assertTrue(failed["capture_error"])
                finally:
                    locked.chmod(0o755)


if __name__ == "__main__":
    unittest.main()
