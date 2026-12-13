"""Offline adapter tests for codex, claude, grok, agy, mcode, and kimi using mock CLI binaries."""

from __future__ import annotations

import json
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


class AdaptersTests(unittest.TestCase):
    def test_codex_sandbox_claude_readonly_and_grok_omits_default_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            work = root / "trust-but-verify-test"
            work.mkdir()
            brief = work / "brief.md"
            brief.write_text("# Brief\n", encoding="utf-8")
            fake_bin = root / "bin"
            fake_bin.mkdir()

            codex_log = root / "codex_args.json"
            _write_exec(
                fake_bin / "codex",
                f"""
import json, sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("OpenAI Codex v0.176.0"); sys.exit(0)
if args and args[0] == "sandbox":
    print("sandbox_apply: Operation not permitted", file=sys.stderr); sys.exit(1)
pathlib.Path({str(codex_log)!r}).write_text(json.dumps([args, sys.stdin.read()]), encoding="utf-8")
if "resume" in args:
    print("Unknown session", file=sys.stderr)
    sys.exit(1)
out_idx = args.index("-o") + 1
pathlib.Path(args[out_idx]).write_text("### Lens: code-review\\nInspected scope: src.py\\nNo findings\\n", encoding="utf-8")
print(
    "OpenAI Codex v0.176.0\\nsession id: cx-1\\nmodel: parsed-codex\\n"
    "sandbox: " + args[args.index("--sandbox") + 1],
    file=sys.stderr,
)
""",
            )

            claude_log = root / "claude_args.json"
            _write_exec(
                fake_bin / "claude",
                f"""
import json, sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.345 (Claude Code)"); sys.exit(0)
pathlib.Path({str(claude_log)!r}).write_text(json.dumps(args), encoding="utf-8")
print(json.dumps({{"type": "system", "session_id": "cl-9", "model": "claude-parsed"}}), flush=True)
print(json.dumps({{
    "type": "result", "session_id": "cl-9", "num_turns": 2,
    "result": "### Lens: ripple\\nInspected scope: src.py\\nNo findings",
}}), flush=True)
""",
            )

            grok_log = root / "grok_args.json"
            _write_exec(
                fake_bin / "grok",
                f"""
import json, sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("grok 1.0.106"); sys.exit(0)
pathlib.Path({str(grok_log)!r}).write_text(json.dumps(args), encoding="utf-8")
print(json.dumps({{"session_id": "gk-42", "result": "### Lens: ripple\\nInspected scope: src.py\\nNo findings", "num_turns": 2}}))
""",
            )

            with (
                mock.patch("registry.resolve_binary", side_effect=lambda c, cfg=None: str(fake_bin / c)),
                mock.patch(
                    "registry.probe_local_cli",
                    return_value={"local_config_model": "", "local_config_effort": ""},
                ),
            ):
                diff = work / "diff.patch"
                diff.write_text("-x = 1\n+x = 2\n", encoding="utf-8")
                cx_blocked = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="cx",
                        cli="codex",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        diff_path=diff,
                        model="requested-model",
                        effort="high",
                        lenses=["code-review"],
                    ),
                    cfg={},
                )
                self.assertEqual(cx_blocked["status"], "success")
                self.assertEqual(cx_blocked["codex_input_mode"], "supplied")
                self.assertNotIn("nested_sandbox_blocked", cx_blocked)
                self.assertEqual(cx_blocked["missing_lenses"], [])
                cx_args, prompt = json.loads(codex_log.read_text(encoding="utf-8"))
                self.assertEqual(cx_args[cx_args.index("--sandbox") + 1], "read-only")
                self.assertEqual(cx_args[cx_args.index("-m") + 1], "requested-model")
                self.assertIn('model_reasoning_effort="high"', cx_args)
                self.assertIn('approval_policy="never"', cx_args)
                disabled = {cx_args[i + 1] for i, arg in enumerate(cx_args) if arg == "--disable"}
                self.assertTrue({"shell_tool", "unified_exec", "hooks", "plugins", "multi_agent", "goals"} <= disabled)
                self.assertIn(brief.read_text(encoding="utf-8"), prompt)
                self.assertIn(diff.read_text(encoding="utf-8"), prompt)

                resumed = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="follow",
                        cli="codex",
                        repo_root=repo,
                        work_dir=work,
                        lenses=["ripple"],
                        resume_session="cx-1",
                        followup_text="Recheck the caller at src.py:1.",
                    ),
                    cfg={},
                )
                self.assertEqual(resumed["status"], "failed")
                self.assertEqual(resumed["codex_input_mode"], "supplied")
                self.assertEqual(resumed["missing_lenses"], ["ripple"])
                self.assertNotIn("nested_sandbox_blocked", resumed)
                cx_args, prompt = json.loads(codex_log.read_text(encoding="utf-8"))
                self.assertEqual(cx_args[:3], ["exec", "resume", "cx-1"])
                self.assertIn('sandbox_mode="read-only"', cx_args)
                self.assertIn("shell_tool", cx_args)
                self.assertIn("Recheck the caller at src.py:1.", prompt)

                # Explicit opt-in runs without hardcoded -m or effort flags.
                cx_opt = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="cx2",
                        cli="codex",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        lenses=["code-review"],
                        allow_nested_sandbox_fallback=True,
                    ),
                    cfg={},
                )
                self.assertEqual(cx_opt["status"], "success")
                self.assertNotIn("nested_sandbox_blocked", cx_opt)
                self.assertEqual(cx_opt["model"], "parsed-codex")
                self.assertEqual(cx_opt["model_source"], "parsed")
                self.assertNotIn("codex_input_mode", cx_opt)
                cx_args, prompt = json.loads(codex_log.read_text(encoding="utf-8"))
                self.assertEqual(cx_args[cx_args.index("--sandbox") + 1], "danger-full-access")
                self.assertEqual(prompt, brief.read_text(encoding="utf-8"))
                self.assertNotIn("-m", cx_args)
                self.assertFalse(any("model_reasoning_effort" in a for a in cx_args))

                # Claude headless read-only flags + depth=deep -> --effort xhigh.
                cl_res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="cl1",
                        cli="claude",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        depth="deep",
                        lenses=["ripple"],
                    ),
                    cfg={},
                )
                self.assertEqual(cl_res["status"], "success")
                self.assertEqual(cl_res["session_id"], "cl-9")
                self.assertEqual(cl_res["model"], "claude-parsed")
                self.assertEqual(cl_res["model_source"], "parsed")
                cl_args = json.loads(claude_log.read_text(encoding="utf-8"))
                self.assertNotIn("diff.patch", " ".join(cl_args))
                self.assertIn("--tools", cl_args)
                self.assertEqual(cl_args[cl_args.index("--tools") + 1], "Read,Grep,Glob")
                self.assertIn("--permission-mode", cl_args)
                self.assertEqual(cl_args[cl_args.index("--permission-mode") + 1], "plan")
                self.assertIn("--strict-mcp-config", cl_args)
                self.assertIn("--verbose", cl_args)
                self.assertEqual(cl_args[cl_args.index("--effort") + 1], "xhigh")
                self.assertNotIn("--model", cl_args)

                # Grok standard run omits -m and --reasoning-effort when unset.
                gk = adapters.run_adapter(
                    adapters.AdapterRequest(job_id="gk", cli="grok", repo_root=repo, work_dir=work, brief_path=brief),
                    cfg={},
                )
                self.assertEqual(gk["status"], "success")
                self.assertEqual(gk["model"], "CLI default")
                self.assertEqual(gk["model_source"], "CLI default")
                gk_args = json.loads(grok_log.read_text(encoding="utf-8"))
                self.assertNotIn("-m", gk_args)
                self.assertNotIn("--reasoning-effort", gk_args)

    def test_agy_mcp_deny_display_effort_mcode_stdin_and_kimi_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            work = root / "trust-but-verify-adapters"
            work.mkdir()
            brief = work / "brief.md"
            brief.write_text("# Brief\n", encoding="utf-8")
            fake_bin = root / "bin"
            fake_bin.mkdir()

            agy_log = root / "agy_call.json"
            _write_exec(
                fake_bin / "agy",
                f"""
import json, sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("1.5.27"); sys.exit(0)
settings_path = args[args.index("--settings") + 1]
settings = json.loads(pathlib.Path(settings_path).read_text(encoding="utf-8"))
pathlib.Path({str(agy_log)!r}).write_text(json.dumps({{"args": args, "settings": settings}}), encoding="utf-8")
print(json.dumps({{
    "status": "SUCCESS", "conversation_id": "c-1",
    "response": "### Lens: code-review\\nInspected scope: src.py\\nNo findings",
}}))
""",
            )
            mcode_log = root / "mcode_call.json"
            _write_exec(
                fake_bin / "mcode",
                f"""
import json, sys, pathlib
args = sys.argv[1:]
if args == ["--version"]:
    print("0.7.9"); sys.exit(0)
pathlib.Path({str(mcode_log)!r}).write_text(
    json.dumps({{"args": args, "stdin": sys.stdin.read()}}), encoding="utf-8"
)
print(json.dumps({{"status": "succeeded", "sessionId": "mc-2", "output": "ok"}}))
""",
            )
            _write_exec(
                fake_bin / "kimi",
                """
import json, sys
print(json.dumps({"role": "meta", "type": "session.resume_hint", "session_id": "km-1"}))
print(json.dumps({"role": "assistant", "content": "### Lens: code-review\\nInspected scope: src.py\\nNo findings"}))
""",
            )

            with (
                mock.patch("registry.resolve_binary", side_effect=lambda c, cfg=None: str(fake_bin / c)),
                mock.patch(
                    "registry.probe_local_cli",
                    return_value={"local_config_model": "Example Model (XHigh)", "local_config_effort": "xhigh"},
                ),
            ):
                agy_res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="a1",
                        cli="agy",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        depth="light",
                        lenses=["code-review", "security"],
                    ),
                    cfg={},
                )
                self.assertEqual(agy_res["effort"], "xhigh")
                self.assertEqual(agy_res["effort_source"], "local config")
                self.assertEqual(agy_res["missing_lenses"], ["security"])
                self.assertTrue(any("light ignored" in n for n in agy_res["notes"]))
                agy_call = json.loads(agy_log.read_text(encoding="utf-8"))
                self.assertNotIn("--effort", agy_call["args"])
                self.assertIn("--mode", agy_call["args"])
                self.assertIn("mcp(*)", agy_call["settings"]["permissions"]["deny"])

                km_res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="k1", cli="kimi", repo_root=repo, work_dir=work, brief_path=brief, depth="deep"
                    ),
                    cfg={},
                )
                self.assertEqual(km_res["status"], "success")
                self.assertTrue(any("deep ignored" in n for n in km_res["notes"]))

                mc_res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="m1",
                        cli="mcode",
                        repo_root=repo,
                        work_dir=work,
                        resume_session="mc-1",
                        followup_text="- inspect F01",
                    ),
                    cfg={},
                )
                self.assertEqual(mc_res["status"], "success")
                mc_call = json.loads(mcode_log.read_text(encoding="utf-8"))
                self.assertNotIn("diff.patch", " ".join(mc_call["args"]))
                self.assertIn("--input", mc_call["args"])
                self.assertEqual(mc_call["stdin"], "- inspect F01")


if __name__ == "__main__":
    unittest.main()
