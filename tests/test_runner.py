"""End-to-end offline tests for audit_runner subcommands, streaming timeouts, and cleanup ownership."""

from __future__ import annotations

import contextlib
import io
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
import stream_filters


def _write_exec(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _init_git_repo(repo: Path) -> None:
    for cmd in (
        ["git", "-C", str(repo), "init", "-b", "main"],
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"],
        ["git", "-C", str(repo), "config", "user.name", "T"],
    ):
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (repo / "src.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, stdout=subprocess.DEVNULL)
    (repo / "src.py").write_text("x = 2\n", encoding="utf-8")


class RunnerTests(unittest.TestCase):
    def invoke(self, repo: Path, *args: str) -> dict:
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(audit_runner.main([*args, "--repo", str(repo)]), 0)
        return json.loads(stdout.getvalue())

    def test_blocked_codex_reviews_supplied_source_and_resumes_without_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
            binary = _write_exec(
                root / "codex",
                """
import pathlib, sys
args = sys.argv[1:]
if args[0] == "sandbox":
    sys.exit("sandbox_apply: Operation not permitted")
if args[0] == "--version":
    sys.exit(0)
prompt = sys.stdin.read()
assert "shell_tool" in args and "danger-full-access" not in args
assert (args[3:7] if args[1] == "resume" else args[5:9]) == ["-m", "review-model", "-c", 'model_reasoning_effort="high"']
if args[1] == "resume":
    assert args[2] == "session1" and 'sandbox_mode="read-only"' in args
    assert "Check F01 again" in prompt
    answer = "Retract F01. See a.py:1."
else:
    assert args[args.index("--sandbox") + 1] == "read-only" and "a.py:1 x = 1" in prompt
    answer = "### Lens: code-review\\nInspected scope: a.py:1\\nNo findings\\n"
    answer += "### Lens: ripple\\nInspected scope: a.py:1\\nUncovered: no callers"
print("session id: session1", file=sys.stderr)
pathlib.Path(args[args.index("-o") + 1]).write_text(answer, encoding="utf-8")
""",
            )

            def review(lenses, **fields):
                work = Path(self.invoke(repo, "prepare")["work_dir"])
                if not fields:
                    brief = work / "brief.md"
                    brief.write_text("Inspect supplied material", encoding="utf-8")
                    fields.update(brief_path=str(brief), targets=["a.py"])
                job = dict(cli="codex", model="review-model", effort="high", lenses=lenses, **fields)
                jobs = work / "jobs.json"
                jobs.write_text(json.dumps([job]), encoding="utf-8")
                args = ("--work-dir", str(work), "--jobs", str(jobs), "--config", str(root / "cfg"))
                summary = self.invoke(repo, "run", *args)
                result = summary["results"][0]
                self.assertEqual(result["status"], "success")
                self.assertEqual(result["codex_input_mode"], "supplied")
                self.assertTrue(summary["baseline"]["clean"] and summary["cleaned_up"] == ("resume_session" in job))
                return result, summary["baseline"]["digest"]

            with (
                mock.patch("tempfile.tempdir", str(root)),
                mock.patch("registry.resolve_binary", return_value=str(binary)),
                mock.patch("registry.probe_local_cli", return_value={}),
            ):
                first, digest = review(["code-review", "ripple"])
                self.assertEqual(first["lens_coverage"]["ripple"], "partial")
                followup, _ = review(
                    ["code-review"],
                    resume_session=first["session_id"],
                    previous_digest=digest,
                    followup_text="Check F01 again",
                )
                self.assertEqual(followup["missing_lenses"], [])

    def test_codex_sandbox_block_during_exec_reports_failure_and_retains_clean_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
            binary = _write_exec(
                root / "codex",
                """
import sys
if sys.argv[1] == "exec":
    print("sandbox_apply: Operation not permitted", file=sys.stderr)
    sys.exit(1)
""",
            )

            with mock.patch("tempfile.tempdir", str(root)):
                prepared = self.invoke(repo, "prepare")
                work = Path(prepared["work_dir"])
                brief = work / "brief.md"
                brief.write_text("Review a.py", encoding="utf-8")
                jobs = work / "jobs.json"
                job = {"cli": "codex", "lenses": ["code-review", "ripple"], "brief_path": str(brief)}
                jobs.write_text(json.dumps([job]), encoding="utf-8")
                with (
                    mock.patch("registry.resolve_binary", return_value=str(binary)),
                    mock.patch("registry.probe_local_cli", return_value={}),
                ):
                    summary = self.invoke(
                        repo, "run", "--work-dir", str(work), "--jobs", str(jobs), "--config", str(root / "none")
                    )
                result = summary["results"][0]
                self.assertEqual(result["status"], "failed")
                self.assertIs(result.get("nested_sandbox_blocked"), True)
                self.assertEqual(result["missing_lenses"], job["lenses"])
                self.assertTrue(summary["baseline"]["clean"])
                self.assertEqual(summary["workdir_retained_reason"], "failed_job")
                self.assertTrue(brief.is_file())
                verified = self.invoke(repo, "verify", "--work-dir", str(work))
                self.assertEqual(verified["baseline"]["digest"], prepared["digest"])
                self.assertTrue(verified["cleaned_up"])
                self.assertFalse(work.exists())

    def test_cold_review_requires_lenses_before_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            work = root / "work"
            args = ["--repo", str(repo), "--work-dir", str(work)]
            self.assertEqual(audit_runner.main(["prepare", *args]), 0)
            brief = work / "brief.md"
            brief.write_text("Review a.py", encoding="utf-8")
            jobs = work / "jobs.json"
            for fields in ({}, {"lenses": []}):
                jobs.write_text(json.dumps([{"cli": "grok", "brief_path": str(brief), **fields}]), encoding="utf-8")
                with mock.patch("registry.resolve_binary", return_value=None):
                    self.assertEqual(audit_runner.main(["run", *args, "--jobs", str(jobs)]), 1)

    def test_follow_up_requires_unchanged_workspace_before_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            source = repo / "a.py"
            source.write_text("x = 1\n", encoding="utf-8")
            work = root / "work"
            args = ["--repo", str(repo), "--work-dir", str(work)]
            jobs = work / "jobs.json"
            output = root / "result.json"
            calls = root / "calls"
            binary = _write_exec(
                root / "grok",
                f"""
import json, pathlib, sys
if "--version" in sys.argv:
    print("grok 1")
    sys.exit(0)
pathlib.Path({str(calls)!r}).touch()
answer = "Still checking" if "pending" in pathlib.Path(sys.argv[sys.argv.index("--prompt-file")+1]).read_text() else "Retract F01. See a.py:1."
print(json.dumps({{"session_id": "s1", "result": answer}}))
""",
            )

            def prepare():
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(audit_runner.main(["prepare", *args]), 0)
                return json.loads(stdout.getvalue())

            def run(**fields):
                calls.unlink(missing_ok=True)
                jobs.write_text(json.dumps([dict(cli="grok", lenses=["ripple"], **fields)]), encoding="utf-8")
                with (
                    mock.patch("registry.resolve_binary", return_value=str(binary)),
                    mock.patch("pathlib.Path.home", return_value=root),
                ):
                    return audit_runner.main(
                        ["run", *args, "--jobs", str(jobs), "--out", str(output), "--config", str(root / "no-config")]
                    )

            first = prepare()
            brief = work / "brief.md"
            brief.write_text("Review a.py", encoding="utf-8")
            self.assertEqual(run(brief_path=str(brief)), 0)
            summary = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(summary["results"][0]["missing_lenses"], ["ripple"])
            digest = summary["baseline"]["digest"]
            self.assertEqual(first["digest"], digest)
            resume = {"resume_session": "s1", "followup_text": "Recheck F01"}
            self.assertEqual(prepare()["digest"], digest)
            self.assertEqual(run(**resume), 1)
            self.assertFalse(calls.exists())
            for job in (resume, {"brief_path": str(brief)}):
                self.assertEqual(run(previous_digest=digest, **job), 0)
                self.assertTrue(calls.exists())
                result = json.loads(output.read_text(encoding="utf-8"))["results"][0]
                self.assertEqual(result["missing_lenses"], [])

            self.assertEqual(run(previous_digest=digest, resume_session="s1", followup_text="pending"), 0)
            incomplete = json.loads(output.read_text(encoding="utf-8"))["results"][0]
            self.assertEqual(incomplete["missing_lenses"], ["ripple"])

            source.write_text("x = 2\n", encoding="utf-8")
            self.assertEqual(run(previous_digest=digest, **resume), 3)
            self.assertFalse(calls.exists())
            self.assertNotEqual(prepare()["digest"], digest)
            self.assertEqual(run(previous_digest=digest, **resume), 1)
            self.assertFalse(calls.exists())

    def test_dirty_baseline_exit_3_and_cleanup_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            work = Path(tempfile.mkdtemp(prefix="trust-but-verify-dirty-"))
            try:
                self.assertEqual(audit_runner.main(["prepare", "--repo", str(repo), "--work-dir", str(work)]), 0)
                audit_runner._write_owner_marker(work, repo)
                brief = work / "brief.md"
                brief.write_text("# Brief\n", encoding="utf-8")
                jobs = work / "jobs.json"
                jobs.write_text(
                    json.dumps([{"id": "bad", "lenses": ["code-review"], "cli": "grok", "brief_path": str(brief)}]),
                    encoding="utf-8",
                )
                fake_bin = root / "bin"
                fake_bin.mkdir()
                _write_exec(
                    fake_bin / "grok",
                    f"""
import json, sys, pathlib
if sys.argv[1:] == ["--version"]:
    print("grok 1.0.106"); sys.exit(0)
(pathlib.Path({str(repo)!r}) / "sneaky.txt").write_text("mutated", encoding="utf-8")
print(json.dumps({{"session_id": "gk-bad", "result": "ok"}}))
""",
                )
                with (
                    mock.patch("registry.resolve_binary", return_value=str(fake_bin / "grok")),
                    mock.patch(
                        "registry.probe_local_cli",
                        return_value={"local_config_model": "", "local_config_effort": ""},
                    ),
                ):
                    rc = audit_runner.main(
                        [
                            "run",
                            "--repo",
                            str(repo),
                            "--work-dir",
                            str(work),
                            "--jobs",
                            str(jobs),
                            "--config",
                            str(root / "nonexistent-config.json"),
                        ]
                    )
                self.assertEqual(rc, 3)
                self.assertTrue(work.exists())

                # Cleanup rejects tmp root, unmarked dir, and symlink.
                unmarked = Path(tempfile.mkdtemp(prefix="trust-but-verify-unmarked-"))
                sym = Path(tempfile.gettempdir()) / f"trust-but-verify-sym-{os.getpid()}"
                sym.symlink_to(work)
                try:
                    with mock.patch("shutil.rmtree") as rm_mock:
                        for bad_target in (Path(tempfile.gettempdir()), unmarked, sym):
                            self.assertEqual(audit_runner.main(["cleanup", "--work-dir", str(bad_target)]), 1)
                        rm_mock.assert_not_called()
                finally:
                    sym.unlink(missing_ok=True)
                    shutil.rmtree(unmarked, ignore_errors=True)

                # Reject out-of-workdir brief, invalid depth, and --out inside repo.
                self.assertEqual(
                    audit_runner.main(
                        [
                            "run",
                            "--repo",
                            str(repo),
                            "--work-dir",
                            str(work),
                            "--jobs",
                            str(jobs),
                            "--out",
                            str(repo / "leak.json"),
                        ]
                    ),
                    1,
                )
                bad_jobs = [
                    {"id": "d1", "lenses": ["code-review"], "cli": "grok", "brief_path": str(brief), "depth": "ultra"}
                ]
                jobs.write_text(json.dumps(bad_jobs), encoding="utf-8")
                with self.assertRaises(ValueError):
                    audit_runner._load_jobs(jobs, repo, work)

                # Explicit cleanup succeeds on owned temp dir.
                self.assertEqual(audit_runner.main(["cleanup", "--work-dir", str(work)]), 0)
                self.assertFalse(work.exists())
            finally:
                if work.exists():
                    shutil.rmtree(work, ignore_errors=True)

    def test_stream_jsonl_nonblocking_timeout_and_stderr_bound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_jsonl = root / "stream.jsonl"
            script = _write_exec(
                root / "hang_cli",
                """
import json, subprocess, sys, time
print(json.dumps({"role": "assistant", "content": "ok-line"}), flush=True)
sys.stderr.write("E" * 131072)
sys.stderr.flush()
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
sys.stdout.write('{"role":"assistant","content":"partial')
sys.stdout.flush()
time.sleep(30)
""",
            )
            rc, stderr, timed_out = pexec.run_stream_jsonl(
                [str(script)],
                cwd=root,
                env=pexec.build_child_env(),
                out_jsonl=out_jsonl,
                timeout_sec=1.0,
                transform=stream_filters.strip_kimi_line,
            )
            self.assertTrue(timed_out)
            self.assertEqual(rc, 124)
            self.assertIn("ok-line", out_jsonl.read_text(encoding="utf-8"))
            self.assertLessEqual(len(stderr), pexec.MAX_STDERR_BYTES)

    def test_runner_end_to_end_with_optional_user_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            work = Path(tempfile.mkdtemp(prefix="trust-but-verify-cfg-"))
            try:
                self.assertEqual(audit_runner.main(["prepare", "--repo", str(repo), "--work-dir", str(work)]), 0)
                audit_runner._write_owner_marker(work, repo)
                brief = work / "brief.md"
                brief.write_text("# Brief\n", encoding="utf-8")
                cfg_path = root / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "aliases": {"fast": "grok:grok-fast"},
                            "reviewers": {"grok": {"effort": "high"}},
                            "default_output_language": "zh-CN",
                        }
                    ),
                    encoding="utf-8",
                )
                jobs = work / "jobs.json"
                jobs.write_text(
                    json.dumps([{"id": "j1", "lenses": ["code-review"], "cli": "fast", "brief_path": str(brief)}]),
                    encoding="utf-8",
                )
                fake_bin = root / "bin"
                fake_bin.mkdir()
                grok_log = root / "grok_cfg_args.json"
                _write_exec(
                    fake_bin / "grok",
                    f"""
import json, sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("grok 1.0.106"); sys.exit(0)
pathlib.Path({str(grok_log)!r}).write_text(json.dumps(args), encoding="utf-8")
print(json.dumps({{"session_id": "gk-cfg", "result": "### Lens: code-review\\nInspected scope: src.py\\nNo findings"}}))
""",
                )
                out_json = root / "summary.json"
                with (
                    mock.patch("registry.resolve_binary", return_value=str(fake_bin / "grok")),
                    mock.patch(
                        "registry.probe_local_cli",
                        return_value={"local_config_model": "", "local_config_effort": ""},
                    ),
                ):
                    rc = audit_runner.main(
                        [
                            "run",
                            "--repo",
                            str(repo),
                            "--work-dir",
                            str(work),
                            "--jobs",
                            str(jobs),
                            "--config",
                            str(cfg_path),
                            "--out",
                            str(out_json),
                        ]
                    )
                self.assertEqual(rc, 0)
                summary = json.loads(out_json.read_text(encoding="utf-8"))
                self.assertTrue(summary["cleaned_up"])
                self.assertTrue(summary["baseline"]["clean"])
                item = summary["results"][0]
                self.assertEqual(item["cli"], "grok")
                self.assertEqual(item["model"], "grok-fast")
                self.assertEqual(item["model_source"], "user config")
                self.assertEqual(item["effort"], "high")
                self.assertEqual(item["effort_source"], "user config")
                passed_args = json.loads(grok_log.read_text(encoding="utf-8"))
                self.assertEqual(passed_args[passed_args.index("-m") + 1], "grok-fast")
                self.assertEqual(passed_args[passed_args.index("--reasoning-effort") + 1], "high")
            finally:
                if work.exists():
                    shutil.rmtree(work, ignore_errors=True)

    def test_verify_subcommand_clean_dirty_and_missing_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            # 1. Clean verify with --keep-workdir, then clean auto-cleanup.
            work_clean = Path(tempfile.mkdtemp(prefix="trust-but-verify-vclean-"))
            try:
                rc_prep = audit_runner.main(["prepare", "--repo", str(repo), "--work-dir", str(work_clean)])
                self.assertEqual(rc_prep, 0)
                audit_runner._write_owner_marker(work_clean)
                rc_keep = audit_runner.main(
                    ["verify", "--repo", str(repo), "--work-dir", str(work_clean), "--keep-workdir"]
                )
                self.assertEqual(rc_keep, 0)
                self.assertTrue(work_clean.exists())
                rc_ok = audit_runner.main(["verify", "--repo", str(repo), "--work-dir", str(work_clean)])
                self.assertEqual(rc_ok, 0)
                self.assertFalse(work_clean.exists())
            finally:
                if work_clean.exists():
                    shutil.rmtree(work_clean, ignore_errors=True)

            # 2. Dirty repo fails closed with exit code 3 and retains work_dir.
            work_dirty = Path(tempfile.mkdtemp(prefix="trust-but-verify-vdirty-"))
            try:
                audit_runner._write_owner_marker(work_dirty, repo)
                self.assertEqual(audit_runner.main(["prepare", "--repo", str(repo), "--work-dir", str(work_dirty)]), 0)
                (repo / "mutated.txt").write_text("oops\n", encoding="utf-8")
                self.assertEqual(audit_runner.main(["verify", "--repo", str(repo), "--work-dir", str(work_dirty)]), 3)
                self.assertTrue(work_dirty.exists())
            finally:
                shutil.rmtree(work_dirty, ignore_errors=True)

            # 3. Missing baseline.json fails closed with exit code 3.
            work_missing = Path(tempfile.mkdtemp(prefix="trust-but-verify-vmis-"))
            try:
                audit_runner._write_owner_marker(work_missing, repo)
                self.assertEqual(audit_runner.main(["verify", "--repo", str(repo), "--work-dir", str(work_missing)]), 3)
                self.assertTrue(work_missing.exists())
            finally:
                shutil.rmtree(work_missing, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
