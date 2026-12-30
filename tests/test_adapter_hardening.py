"""Regression tests for adapter budgets, timeouts, resume safety, and worker exception handling."""

from __future__ import annotations

import json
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

import adapters
import audit_runner
import isolation  # noqa: F401
import process_exec as pexec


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


class AdapterHardeningTests(unittest.TestCase):
    def test_partial_follow_up_uses_evidence_instead_of_lens_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = adapters.AdapterRequest(
                job_id="followup",
                cli="agy",
                repo_root=root,
                work_dir=root,
                resume_session="s1",
                followup_text="Recheck F01",
                lenses=["ripple"],
            )
            for answer, missing in (
                ("Retract F01. See a.py:1.", []),
                ("确认，见 `src/订单.py:12`。", []),
                ("Confirmed at src/main.py:12:34", []),
                ("Confirmed at Makefile:8", []),
                ("撤回，参见commit 1234567。", []),
                ("撤回，参见 commit `abcdef123`。", []),
                ("Inconclusive: 缺少上游契约", []),
                ("结论为Inconclusive，缺少上游契约", []),
                ("Checking since 10:30", ["ripple"]),
                ("已检查到10:30，还在看。", ["ripple"]),
                ("ETA:10:30", ["ripple"]),
                ("Still checking http://localhost:8080", ["ripple"]),
                ("Checking https://example.org:8080/", ["ripple"]),
                ("Progress:1/3", ["ripple"]),
                ("Inconclusive", ["ripple"]),
            ):
                raw = {"status": "timeout_partial", "report": answer, "exit_code": 124}
                with (
                    mock.patch("registry.resolve_binary", return_value="/fake/agy"),
                    mock.patch.dict(adapters.DISPATCH, {"agy": mock.Mock(return_value=raw)}),
                ):
                    result = adapters.run_adapter(req, cfg={}, local_defaults=("", "", None))
                self.assertEqual(result["status"], "timeout_partial")
                with self.subTest(answer=answer):
                    self.assertEqual(result["missing_lenses"], missing)

    def test_timeout_partial_missing_lenses_budget_gate_kimi_resume_and_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git(repo)
            work = root / "work"
            work.mkdir()
            brief = work / "brief.md"
            brief.write_text("# Brief\n", encoding="utf-8")
            fake_bin = root / "bin"
            fake_bin.mkdir()

            # Real kimi forbids combining --agent-file with -S; enforce that in mock.
            kimi_log = root / "kimi_calls.jsonl"
            _write_exec(
                fake_bin / "kimi",
                f"""
import json, sys, pathlib
args = sys.argv[1:]
if "--agent-file" in args and "-S" in args:
    print("Error: --agent-file cannot be combined with --session", file=sys.stderr)
    sys.exit(2)
with open({str(kimi_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
print(json.dumps({{"role": "assistant", "content": "### Lens: code-review\\nInspected scope: src.py\\nNo findings"}}))
""",
            )

            # Codex user-config fallback opt-in + timeout_partial missing_lenses check.
            codex_bin = _write_exec(
                fake_bin / "codex",
                """
import sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("OpenAI Codex v0.176.0"); sys.exit(0)
if args and args[0] == "sandbox":
    print("sandbox_apply: Operation not permitted", file=sys.stderr); sys.exit(1)
out_idx = args.index("-o") + 1
pathlib.Path(args[out_idx]).write_text("### Lens: code-review\\nInspected scope: src.py\\nNo findings\\n", encoding="utf-8")
print("OpenAI Codex v0.176.0\\nsession id: cx-cfg\\nmodel: parsed-cx", file=sys.stderr)
""",
            )

            with (
                mock.patch("registry.resolve_binary", side_effect=lambda c, cfg=None: str(fake_bin / c)),
                mock.patch(
                    "registry.probe_local_cli",
                    return_value={"local_config_model": "", "local_config_effort": ""},
                ),
            ):
                # 1. Kimi fails closed on over-budget lenses (> 2); Cold uses --agent-file, -S omits it.
                km_over = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="k-over",
                        cli="kimi",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        lenses=["code-review", "security", "ripple"],
                    ),
                    cfg={},
                )
                self.assertEqual(km_over["status"], "failed")
                self.assertEqual(km_over["missing_lenses"], ["code-review", "security", "ripple"])
                self.assertFalse(kimi_log.exists())

                km_cold = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="k-cold",
                        cli="kimi",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        lenses=["code-review"],
                    ),
                    cfg={},
                )
                self.assertEqual(km_cold["status"], "success")

                km_res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="k-res",
                        cli="kimi",
                        repo_root=repo,
                        work_dir=work,
                        resume_session="km-99",
                        followup_text="recheck F01",
                        lenses=["code-review"],
                    ),
                    cfg={},
                )
                self.assertEqual(km_res["status"], "incomplete")
                self.assertEqual(km_res["missing_lenses"], ["code-review"])
                km_calls = [json.loads(line) for line in kimi_log.read_text(encoding="utf-8").splitlines()]
                self.assertIn("--agent-file", km_calls[0])
                profile = Path(km_calls[0][km_calls[0].index("--agent-file") + 1])
                self.assertNotIn("diff.patch", profile.read_text(encoding="utf-8"))
                granted = Path(km_calls[0][km_calls[0].index("--add-dir") + 1])
                self.assertEqual(list(granted.iterdir()), [granted / "brief.md"])
                self.assertNotIn("--add-dir", km_calls[1])
                self.assertNotIn("-S", km_calls[0])
                self.assertIn("-S", km_calls[1])
                self.assertNotIn("--agent-file", km_calls[1])

                # 2. Codex honors user_config allow_nested_sandbox_fallback=True.
                cx_cfg_res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="cx-u",
                        cli="codex",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        lenses=["code-review"],
                    ),
                    cfg={"reviewers": {"codex": {"allow_nested_sandbox_fallback": True}}},
                )
                self.assertEqual(cx_cfg_res["status"], "success")
                self.assertTrue(any("user config" in n for n in cx_cfg_res["notes"]))

                # 3. timeout_partial populates missing_lenses + redacts secrets in anomalies.
                partial_stub = mock.Mock(
                    return_value={
                        "status": "timeout_partial",
                        "report": "### Lens: code-review\nInspected scope: src.py\nNo findings",
                        "anomalies": ["failed with Bearer secret123456789"],
                        "exit_code": 124,
                    }
                )
                with mock.patch.dict(adapters.DISPATCH, {"agy": partial_stub}):
                    agy_res = adapters.run_adapter(
                        adapters.AdapterRequest(
                            job_id="a-to",
                            cli="agy",
                            repo_root=repo,
                            work_dir=work,
                            brief_path=brief,
                            lenses=["code-review", "security"],
                        ),
                        cfg={},
                    )
                partial_stub.assert_called_once()
                self.assertEqual(agy_res["missing_lenses"], ["security"])
                self.assertFalse(any("secret123456789" in a for a in agy_res["anomalies"]))

            # 4. probe_exec_sandbox returns ("unknown", False) on unrecognized error.
            bad_probe = _write_exec(
                fake_bin / "codex_unknown", "import sys\nprint('weird err', file=sys.stderr)\nsys.exit(2)\n"
            )
            self.assertEqual(pexec.probe_exec_sandbox("codex", str(bad_probe)), ("unknown", False))
            self.assertEqual(pexec.probe_exec_sandbox("codex", str(codex_bin)), ("blocked", True))

            # 5. run_capture enforces max_stdout_bytes and reports truncation.
            noisy = _write_exec(fake_bin / "noisy", "import sys\nsys.stdout.write('A' * 4096)\n")
            trunc: list[bool] = []
            rc, out, _err, to = pexec.run_capture(
                [str(noisy)],
                cwd=root,
                env=pexec.build_child_env(),
                stdin_text=None,
                timeout_sec=5.0,
                max_stdout_bytes=512,
                truncated_out=trunc,
            )
            self.assertEqual(rc, 0)
            self.assertFalse(to)
            self.assertEqual(len(out), 512)
            self.assertTrue(trunc)

    def test_opencode_default_slow_budget_single_read_and_exception_missing_lenses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git(repo)
            work = Path(tempfile.mkdtemp(prefix="trust-but-verify-ocslow-"))
            try:
                self.assertEqual(audit_runner.main(["prepare", "--repo", str(repo), "--work-dir", str(work)]), 0)
                brief = work / "brief.md"
                brief.write_text("# Brief\n", encoding="utf-8")
                cfg_path = root / "cfg.json"
                cfg_path.write_text(json.dumps({"slow_model_patterns": ["*/slow-tier/*"]}), encoding="utf-8")
                jobs = work / "jobs.json"
                jobs.write_text(
                    json.dumps(
                        [
                            {
                                "id": "oc-slow",
                                "cli": "opencode",
                                "brief_path": str(brief),
                                "lenses": ["code-review", "security", "ripple"],
                            }
                        ]
                    ),
                    encoding="utf-8",
                )
                oc_cfg = {"model": "router/slow-tier/model-x"}
                run_args = [
                    "run",
                    "--repo",
                    str(repo),
                    "--work-dir",
                    str(work),
                    "--jobs",
                    str(jobs),
                    "--config",
                    str(cfg_path),
                ]

                # 1. Pre-dispatch budget validation rejects 3 lenses on opencode default slow model.
                with (
                    mock.patch("opencode_adapter.read_opencode_config", return_value=oc_cfg) as oc_read,
                    mock.patch("adapters.run_adapter") as run_mock,
                ):
                    rc = audit_runner.main(run_args)
                self.assertEqual(rc, 1)
                run_mock.assert_not_called()
                self.assertEqual(oc_read.call_count, 1)

                # 2. run_adapter reads opencode.json once and forwards local_cfg to run_opencode.
                oc_stub = mock.Mock(
                    return_value={
                        "status": "success",
                        "report": "### Lens: code-review\nInspected scope: src.py\nNo findings",
                    }
                )
                with (
                    mock.patch("opencode_adapter.read_opencode_config", return_value=oc_cfg) as oc_read2,
                    mock.patch("registry.resolve_binary", return_value="/fake/opencode"),
                    mock.patch.dict(adapters.DISPATCH, {"opencode": oc_stub}),
                ):
                    res = adapters.run_adapter(
                        adapters.AdapterRequest(
                            job_id="oc-1",
                            cli="opencode",
                            repo_root=repo,
                            work_dir=work,
                            brief_path=brief,
                            lenses=["code-review"],
                        ),
                        cfg={"slow_model_patterns": ["*/slow-tier/*"]},
                    )
                self.assertEqual(res["status"], "success")
                self.assertEqual(oc_read2.call_count, 1)
                self.assertEqual(oc_stub.call_args.kwargs.get("local_cfg"), oc_cfg)

                # 3. Unexpected exception in worker thread populates missing_lenses.
                jobs.write_text(
                    json.dumps(
                        [
                            {
                                "id": "boom",
                                "cli": "grok",
                                "brief_path": str(brief),
                                "lenses": ["code-review", "ripple"],
                            }
                        ]
                    ),
                    encoding="utf-8",
                )
                out_json = root / "boom.json"
                exc_args = [
                    "run",
                    "--repo",
                    str(repo),
                    "--work-dir",
                    str(work),
                    "--jobs",
                    str(jobs),
                    "--out",
                    str(out_json),
                ]
                with (
                    mock.patch("adapters.run_adapter", side_effect=RuntimeError("boom")),
                    mock.patch("registry.probe_local_cli", return_value={"local_config_model": ""}),
                ):
                    rc_exc = audit_runner.main(exc_args)
                self.assertEqual(rc_exc, 0)
                summary = json.loads(out_json.read_text(encoding="utf-8"))
                self.assertEqual(summary["results"][0]["missing_lenses"], ["code-review", "ripple"])
            finally:
                shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
