"""Round-3 regression tests covering AGY regex, Git/non-Git baselines, stderr head+tail, and retries."""

from __future__ import annotations

import json
import os
import re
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

import adapters
import audit_runner
import isolation  # noqa: F401
import parsers
import process_exec as pexec
import registry
import safe_io
import session_store
import stream_filters
import workspace


def _write_exec(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _init_git(repo: Path) -> None:
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")


class Round3HardeningTests(unittest.TestCase):
    def test_f01_agy_regex_cross_engine_and_git_env_stripping(self) -> None:
        py_re = re.compile(registry.AGY_READONLY_CMD_REGEX)

        def _grep_ok(cmd: str) -> bool:
            proc = subprocess.run(
                ["grep", "-Eq", registry.AGY_READONLY_CMD_REGEX],
                input=cmd + "\n",
                text=True,
                capture_output=True,
                check=False,
            )
            return proc.returncode == 0

        for allowed in (
            "git status",
            "git -C /repo diff HEAD",
            "git diff -- README.md",
            "git diff --stat --oneline -- src/app.py",
            "git log --oneline -n 10 -- README.md",
            "git show --stat HEAD:README.md",
            "rg -n --glob '*.py' pattern src/",
            "rg --files-with-matches --smart-case foo skills/",
        ):
            self.assertTrue(_grep_ok(allowed), f"grep -Eq should allow: {allowed}")
            self.assertIsNotNone(py_re.fullmatch(allowed), f"Python re should allow: {allowed}")

        for denied in (
            "rg --pre /bin/sh foo",
            "rg --pre=sh foo",
            "rg --pre-glob '*.py' foo",
            "rg --hostname-bin /bin/sh foo",
            "rg --generate complete-bash",
            "git diff --ext-diff HEAD",
            "git show --textconv HEAD:README.md",
            "git cat-file --filters HEAD:README.md",
            "git diff --output=/tmp/x",
            "sort -o /tmp/evil a.txt",
            "uniq a.txt /tmp/evil",
            "fd -x touch /tmp/evil",
        ):
            self.assertFalse(_grep_ok(denied), f"grep -Eq should deny: {denied}")
            self.assertIsNone(py_re.fullmatch(denied), f"Python re should deny: {denied}")

        # build_child_env strips GIT_EXTERNAL_DIFF and blocks extra_env from re-injecting stripped vars.
        with mock.patch.dict(os.environ, {"GIT_EXTERNAL_DIFF": "/tmp/evil.sh", "GITHUB_TOKEN": "ghp_secret123456789"}):
            env = pexec.build_child_env(
                {
                    "OPENCODE_CONFIG_CONTENT": "{}",
                    "ANTHROPIC_API_KEY": "sk-reinjected",
                    "GIT_EXTERNAL_DIFF": "/tmp/evil2.sh",
                    "GITHUB_TOKEN": "ghp_reinjected",
                },
                target_cli="codex",
            )
        self.assertEqual(env.get("OPENCODE_CONFIG_CONTENT"), "{}")
        self.assertNotIn("GIT_EXTERNAL_DIFF", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)

    def test_f02_f08_f10_f12_git_baseline_blindspots_unborn_edits_and_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git(repo)
            (repo / ".gitignore").write_text("ignored_dir/\n", encoding="utf-8")
            _git(repo, "add", ".gitignore")
            _git(repo, "commit", "-m", "ignore")

            base = workspace.capture_baseline(repo)
            self.assertTrue(workspace.verify_baseline(repo, base)["clean"])

            # 1. Ignored directory stays excluded as documented in SECURITY.md.
            (repo / "ignored_dir").mkdir()
            (repo / "ignored_dir" / "tmp.txt").write_text("x", encoding="utf-8")
            self.assertTrue(workspace.verify_baseline(repo, base)["clean"])

            # 2. Unignored empty directory in Git repo is caught as DIRTY.
            (repo / "empty_dir").mkdir()
            chk_empty = workspace.verify_baseline(repo, base)
            self.assertFalse(chk_empty["clean"])
            self.assertIn("empty_dir", chk_empty["changed_files"])
            (repo / "empty_dir").rmdir()
            self.assertTrue(workspace.verify_baseline(repo, base)["clean"])

            # 3. core.fileMode=false + chmod +x on tracked file is caught as DIRTY.
            _git(repo, "config", "core.fileMode", "false")
            old_mode = stat.S_IMODE((repo / "a.py").stat().st_mode)
            (repo / "a.py").chmod(old_mode | stat.S_IXUSR)
            chk_mode = workspace.verify_baseline(repo, base)
            self.assertFalse(chk_mode["clean"])
            self.assertIn("a.py", chk_mode["changed_files"])
            (repo / "a.py").chmod(old_mode)
            self.assertTrue(workspace.verify_baseline(repo, base)["clean"])

            # 4. skip-worktree + modifying tracked file is caught as DIRTY.
            _git(repo, "update-index", "--skip-worktree", "a.py")
            (repo / "a.py").write_text("PWNED\n", encoding="utf-8")
            chk_sw = workspace.verify_baseline(repo, base)
            self.assertFalse(chk_sw["clean"])
            self.assertIn("a.py", chk_sw["changed_files"])

            # 5. Non-Git baseline catches __pycache__ writes (no longer skipped).
            plain = root / "plain"
            plain.mkdir()
            (plain / "mod.py").write_text("x = 1\n", encoding="utf-8")
            ng_base = workspace.capture_baseline(plain)
            (plain / "__pycache__").mkdir()
            (plain / "__pycache__" / "mod.pyc").write_bytes(b"\x00\x01")
            self.assertFalse(workspace.verify_baseline(plain, ng_base)["clean"])

            # 6. Unborn HEAD reflects post-add edits & deletes in working tree.
            unborn = root / "unborn"
            unborn.mkdir()
            _git(unborn, "init", "-b", "main")
            (unborn / "edited.py").write_text("staged_v1\n", encoding="utf-8")
            (unborn / "deleted.py").write_text("gone_v1\n", encoding="utf-8")
            _git(unborn, "add", "edited.py", "deleted.py")
            (unborn / "edited.py").write_text("working_v2\n", encoding="utf-8")
            (unborn / "deleted.py").unlink()
            u_patch = root / "unborn.patch"
            workspace.generate_diff_patch(unborn, u_patch, diff_spec="HEAD")
            txt = u_patch.read_text(encoding="utf-8")
            self.assertIn("working_v2", txt)
            self.assertNotIn("staged_v1", txt)
            self.assertIn("deleted in working tree", txt)

            # 7. --max-file-lines <= 0 rejected.
            for bad_lines in (0, -1, -10):
                with self.assertRaises(ValueError):
                    workspace.generate_diff_patch(unborn, root / "bad.patch", max_file_lines=bad_lines)

    def test_f03_f11_stderr_head_tail_and_overlong_jsonl_discard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Codex startup header survives >64KB stderr alongside trailing error.
            noisy_codex = _write_exec(
                root / "noisy_stderr",
                """
import sys
sys.stderr.write("OpenAI Codex v0.176.0\\nsession id: cx-head-99\\nmodel: parsed-cx\\nreasoning effort: medium\\n")
sys.stderr.write("X" * 65536 + "\\n")
sys.stderr.write("TAIL_SENTINEL_ERROR\\n")
""",
            )
            rc, _out, err, timed_out = pexec.run_capture(
                [str(noisy_codex)], cwd=root, env=pexec.build_child_env(), stdin_text=None, timeout_sec=5.0
            )
            self.assertEqual(rc, 0)
            self.assertFalse(timed_out)
            self.assertLessEqual(len(err), pexec.MAX_STDERR_BYTES)
            parsed = parsers.parse_exec_output("codex", 0, False, err, "### Lens: code-review\nNo findings")
            self.assertEqual(parsed["version"], "OpenAI Codex v0.176.0")
            self.assertEqual(parsed["session_id"], "cx-head-99")
            self.assertEqual(parsed["model"], "parsed-cx")
            self.assertEqual(parsed["effort"], "medium")
            self.assertIn("TAIL_SENTINEL_ERROR", err)

            # 2. Overlong JSONL line (>MAX_STREAM_LINE_BYTES) discards entire tail until newline.
            overlong_cli = _write_exec(
                root / "overlong_jsonl",
                """
import json, sys
sys.stdout.write("A" * 200)
sys.stdout.flush()
sys.stdout.write(json.dumps({"role": "assistant", "content": "TAIL_POISON"}) + "\\n")
sys.stdout.write(json.dumps({"role": "assistant", "content": "GOOD_NEXT_LINE"}) + "\\n")
sys.stdout.flush()
""",
            )
            out_jsonl = root / "stream.jsonl"
            trunc: list[bool] = []
            with mock.patch.object(pexec, "MAX_STREAM_LINE_BYTES", 128):
                rc2, _err2, to2 = pexec.run_stream_jsonl(
                    [str(overlong_cli)],
                    cwd=root,
                    env=pexec.build_child_env(),
                    out_jsonl=out_jsonl,
                    timeout_sec=5.0,
                    transform=stream_filters.strip_kimi_line,
                    truncated_out=trunc,
                    root_dir=root,
                )
            self.assertEqual(rc2, 0)
            self.assertFalse(to2)
            self.assertTrue(trunc)
            content = out_jsonl.read_text(encoding="utf-8")
            self.assertNotIn("TAIL_POISON", content)
            self.assertIn("GOOD_NEXT_LINE", content)

    def test_f04_f05_f06_f07_f09_j06_session_schema_retry_and_cli_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git(repo)
            work = root / "explicit_work"
            work.mkdir()

            # 1. SHA256_HEX_RE rejects trailing newline.
            self.assertIsNone(session_store.SHA256_HEX_RE.match("a" * 64 + "\n"))

            # 2. FIFO owner marker returns False immediately without blocking.
            fifo_dir = root / "fifo_dir"
            fifo_dir.mkdir()
            os.mkfifo(fifo_dir / session_store.OWNER_MARKER)
            fd = os.open(str(fifo_dir), session_store.DIR_OPEN_FLAGS)
            try:
                self.assertFalse(session_store._verify_owner_marker_fd(fd, None))
            finally:
                os.close(fd)

            # 3. prepare_external_output_file rejects hardlinked target without truncating victim.
            victim = root / "victim.md"
            victim.write_text("keep-me", encoding="utf-8")
            hl = work / "out.md"
            os.link(victim, hl)
            with self.assertRaises(ValueError):
                safe_io.prepare_external_output_file(hl, root_dir=work)
            self.assertEqual(victim.read_text(encoding="utf-8"), "keep-me")

            # 4. safe_remove_work_dir never triggers tempfile.gettempdir() when TMPDIR is inside repo.
            inside_tmp = repo / "subtmp"
            inside_tmp.mkdir()
            old_td = tempfile.tempdir
            try:
                tempfile.tempdir = None
                with (
                    mock.patch.dict(os.environ, {"TMPDIR": str(inside_tmp)}, clear=False),
                    mock.patch("tempfile.gettempdir", side_effect=AssertionError("must not probe inside repo")),
                ):
                    self.assertFalse(session_store.safe_remove_work_dir(work, expected_repo_root=repo))
                self.assertEqual(list(inside_tmp.iterdir()), [])
            finally:
                tempfile.tempdir = old_td
                inside_tmp.rmdir()

            # 5. finalize_session populates non-empty retained_reason for unmanaged explicit work_dir.
            base = workspace.capture_baseline(repo)
            chk, cleaned, reason = session_store.finalize_session(repo, work, base)
            self.assertTrue(chk["clean"])
            self.assertFalse(cleaned)
            self.assertEqual(reason, "unmanaged_or_external_workdir")

            # 6. jobs.json rejects non-string model / effort / title.
            brief = work / "brief.md"
            brief.write_text("# Brief\n", encoding="utf-8")
            for bad_field in ({"model": ["x"]}, {"effort": 123}, {"title": {"k": "v"}}):
                jobs = work / "jobs.json"
                jobs.write_text(
                    json.dumps(
                        [{"id": "j1", "lenses": ["code-review"], "cli": "grok", "brief_path": str(brief), **bad_field}]
                    )
                )
                with self.assertRaises(ValueError):
                    audit_runner._load_jobs(jobs, repo, work)

            # 7. In-place retry with same job_id never reads stale codex/mcode output on timeout.
            fake_bin = root / "bin"
            fake_bin.mkdir()
            call_count_file = root / "codex_calls.txt"
            _write_exec(
                fake_bin / "codex",
                f"""
import pathlib, sys, time
args = sys.argv[1:]
if args == ["--version"]: print("OpenAI Codex v0.176.0"); sys.exit(0)
if args[:1] == ["sandbox"]: sys.exit(0)
cf = pathlib.Path({str(call_count_file)!r})
n = int(cf.read_text()) + 1 if cf.exists() else 1
cf.write_text(str(n))
if n == 1:
    pathlib.Path(args[args.index("-o") + 1]).write_text("### Lens: code-review\\nSTALE_R1\\n", encoding="utf-8")
    sys.exit(0)
time.sleep(5)
""",
            )
            with (
                mock.patch("registry.resolve_binary", return_value=str(fake_bin / "codex")),
                mock.patch(
                    "registry.probe_local_cli", return_value={"local_config_model": "", "local_config_effort": ""}
                ),
            ):
                r1 = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="same-id",
                        cli="codex",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        lenses=["code-review"],
                        timeout_sec=5,
                    ),
                    cfg={},
                )
                r2 = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="same-id",
                        cli="codex",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        lenses=["code-review"],
                        timeout_sec=1,
                    ),
                    cfg={},
                )
            self.assertEqual(r1["status"], "incomplete")
            self.assertEqual(r2["status"], "timeout")
            self.assertEqual(r2["report"], "")
            self.assertEqual(r2["missing_lenses"], ["code-review"])

            # 8. probe_local_cli raises ValueError (not KeyError) for unknown CLI.
            with self.assertRaises(ValueError):
                registry.probe_local_cli("unknown-cli-xyz")


if __name__ == "__main__":
    unittest.main()
