"""Offline adapter tests for codex, claude, codebuddy, grok, agy, mcode, and kimi using mock CLI binaries."""

from __future__ import annotations

import json
import os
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
import dispatch
import isolation  # noqa: F401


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
                cl_dir = Path(cl_args[cl_args.index("--add-dir") + 1])
                self.assertEqual(cl_dir.parent, work)
                self.assertEqual(list(cl_dir.iterdir()), [cl_dir / "brief.md"])
                self.assertIn(str(cl_dir / "brief.md"), cl_args[cl_args.index("-p") + 1])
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

    def test_codebuddy_probe_review_and_follow_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text('{"model":"local-model","reasoningEffort":"max"}', encoding="utf-8")
            brief = root / "brief.md"
            diff = root / "changes.patch"
            diff.write_text("+sample", encoding="utf-8")
            brief.write_text(f"Review sample.py using {diff}", encoding="utf-8")
            (root / "brief-other.md").write_text("peer only", encoding="utf-8")
            args_path = root / "args.json"
            _write_exec(
                root / "codebuddy",
                f"""
import json, os, pathlib, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("2.191.3"); sys.exit(0)
assert "ANTHROPIC_API_KEY" not in os.environ
assert os.environ.get("CODEBUDDY_AUTH_TOKEN") == "sample"
pathlib.Path({str(args_path)!r}).write_text(json.dumps(args), encoding="utf-8")
print(json.dumps({{"type": "system", "session_id": "cb-1", "model": "actual", "tools": ["Read", "Write"]}}))
tool = os.environ["SAMPLE_TOOL"]
print(json.dumps({{"type": "assistant", "message": {{"content": [
    {{"type": "tool_use", "name": tool, "input": "private payload"}}
]}}}}))
print(json.dumps({{
    "type": "result", "is_error": False, "permission_denials": ["private payload"] if tool == "Grep" else [],
    "result": "See sample.py:3" if "--resume" in args else "### Lens: ripple\\nInspected scope: sample.py\\nNo findings",
}}))
""",
            )
            env = {
                "PATH": str(root) + os.pathsep + os.environ["PATH"],
                "CODEBUDDY_CONFIG_DIR": tmp,
                "ANTHROPIC_API_KEY": "peer",
                "CODEBUDDY_AUTH_TOKEN": "sample",
                "CODEBUDDY_API_KEY": "sample",
                "SAMPLE_TOOL": "Read",
            }
            with mock.patch.dict(os.environ, env):
                probe = adapters.registry.probe_local_cli("codebuddy", offline=True)
                self.assertTrue(probe["installed"])
                self.assertEqual(probe["local_config_model"], "local-model")
                self.assertEqual(probe["local_config_effort"], "max")
                peer = adapters.pexec.build_child_env(target_cli="claude")
                self.assertNotIn("CODEBUDDY_AUTH_TOKEN", peer)
                self.assertNotIn("CODEBUDDY_API_KEY", peer)
                req = adapters.AdapterRequest(
                    job_id="cb",
                    cli="codebuddy",
                    repo_root=root,
                    work_dir=root,
                    brief_path=brief,
                    diff_path=diff,
                    lenses=["ripple"],
                )
                cold = adapters.run_adapter(req, cfg={})
                self.assertEqual(cold["status"], "success")
                self.assertEqual((cold["model"], cold["model_source"]), ("actual", "parsed"))
                self.assertEqual((cold["effort"], cold["effort_source"]), ("max", "local config"))
                self.assertEqual(cold["session_id"], "cb-1")
                args = json.loads(args_path.read_text(encoding="utf-8"))
                self.assertNotIn("--model", args)
                self.assertNotIn("--effort", args)
                batch = Path(args[args.index("--add-dir") + 1])
                self.assertEqual(batch.parent, root)
                self.assertEqual({f.name for f in batch.iterdir()}, {"brief.md", "diff.patch"})
                self.assertIn(str(batch / "brief.md"), args[-1])
                self.assertIn(str(batch / "diff.patch"), args[-1])
                self.assertEqual((batch / "diff.patch").read_bytes(), diff.read_bytes())
                self.assertNotIn(str(diff), (batch / "brief.md").read_text(encoding="utf-8"))
                req.cli = "second"
                req.depth = "deep"
                req.resume_session = cold["session_id"]
                req.followup_text = "--explain the boundary"
                follow = adapters.run_adapter(req, cfg={"aliases": {"second": "codebuddy:other"}})
                self.assertEqual((follow["status"], follow["cli"]), ("success", "codebuddy"))
                follow_args = json.loads(args_path.read_text(encoding="utf-8"))
                self.assertNotIn("--add-dir", follow_args)
                self.assertEqual(follow_args[-2:], ["--", req.followup_text])
                self.assertEqual(follow_args[follow_args.index("--resume") + 1], "cb-1")
                self.assertEqual(follow_args[follow_args.index("--model") + 1], "other")
                self.assertEqual(follow_args[follow_args.index("--effort") + 1], "xhigh")
                for flags in (args, follow_args):
                    self.assertEqual(flags[flags.index("--tools") + 1], "Read,Grep,Glob")
                    self.assertEqual(flags[flags.index("--permission-mode") + 1], "dontAsk")
                    self.assertEqual(flags[flags.index("--setting-sources") + 1], "user")
                    self.assertIn("--strict-mcp-config", flags)
                    settings = json.loads(flags[flags.index("--settings") + 1])
                    self.assertEqual(settings["permissions"]["allow"], ["Read", "Grep", "Glob"])
                    self.assertTrue(settings["disableAllHooks"])
                for tool in ("Grep", "Write"):
                    os.environ["SAMPLE_TOOL"] = tool
                    rejected = adapters.run_adapter(req, cfg={"aliases": {"second": "codebuddy:other"}})
                    self.assertEqual(rejected["status"], "failed")
                    self.assertIn("codebuddy", rejected["anomalies"][0])
                    stream = (root / "codebuddy-stream-cb.jsonl").read_text(encoding="utf-8")
                    self.assertNotIn("private payload", stream)

    def test_truncated_stream_cannot_credit_a_report_before_a_denial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root / "brief.md"
            brief.write_text("Review sample.py", encoding="utf-8")
            binary = _write_exec(
                root / "mock-reviewer",
                r"""
import json, os, sys
if sys.argv[1:] == ["--version"]:
    print("fixture"); sys.exit(0)
report = "### Lens: ripple\nInspected scope: sample.py:1\nNo findings"
if "--agent-file" in sys.argv:
    print(json.dumps({"role": "assistant", "content": report}))
else:
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": report}]}}))
if os.environ["LIMIT"] == "total":
    for _ in range(12):
        print(json.dumps({"type": "system", "padding": "x" * 200}))
print(json.dumps({"type": "result", "permission_denials": ["x" * (600 if os.environ["LIMIT"] == "line" else 1)]}))
""",
            )
            with (
                mock.patch("registry.resolve_binary", return_value=str(binary)),
                mock.patch("process_exec.MAX_STREAM_LINE_BYTES", 512),
                mock.patch("process_exec.MAX_STREAM_TOTAL_BYTES", 1024),
            ):
                for cli in ("codebuddy", "claude", "kimi"):
                    req = adapters.AdapterRequest("cb", cli, root, root, brief_path=brief, lenses=["ripple"])
                    for limit in ("line", "total"):
                        with self.subTest(cli=cli, limit=limit), mock.patch.dict(os.environ, LIMIT=limit):
                            result = adapters.run_adapter(req, cfg={}, local_defaults=("", "", None))
                            self.assertIn("truncated", str(result["anomalies"]))
                            self.assertEqual(dispatch.coverage([result])["ripple"]["complete"], [])
                            self.assertEqual(result["status"], "failed")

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
                granted = Path(agy_call["args"][agy_call["args"].index("--add-dir") + 1])
                self.assertEqual(list(granted.iterdir()), [granted / "brief.md"])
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
