"""Offline TRAE CLI transport, permission and routing checks."""

from __future__ import annotations

import io
import json
import os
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

import adapters
import audit_runner
import dispatch
import exec_adapter
import isolation  # noqa: F401
import parsers
import process_exec as pexec
import registry
import user_config

FAKE_CLI = r"""#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[1:]
if args[0] == "sandbox":
    platform = "macos" if sys.platform == "darwin" else "linux"
    assert args[1:-1] == [platform, "-c", 'sandbox_mode="read-only"', "--"]
    assert pathlib.Path(args[-1]).name == "true"
    if os.environ.get("TEST_BLOCKED"):
        print("sandbox-exec: sandbox_apply: Operation not permitted", file=sys.stderr)
        sys.exit(71)
    sys.exit(0)
assert args[:4] == ["--ask-for-approval", "never", "exec", "--sandbox"]
assert args[4] == "read-only" and "--ignore-user-config" in args and "--ignore-rules" in args
assert "--skip-git-repo-check" in args and "danger-full-access" not in str(args)
assert "--add-dir" not in args and args[-1] == "-"
assert "OPENAI_API_KEY" not in os.environ
for feature in ("hooks", "plugins", "multi_agent", "multi_agent_v2", "skill_mcp_dependency_install"):
    assert args[args.index(feature)-1] == "--disable"
prompt = sys.stdin.read()
assert prompt not in args
if os.environ.get("TEST_BLOCKED"):
    assert "shell_tool" in args and "unified_exec" in args
    assert "Read" in prompt and "Uncovered" in prompt
    assert "gate.py:2 limit=2" in prompt and "&#36;wait-what" in prompt
    assert "diff.patch" not in prompt
    if "resume" not in args:
        assert "## Supplied patch" in prompt and "+limit" in prompt
    prompt = prompt.split("\n\n## Evidence limits")[0]
if "resume" in args:
    assert args[args.index("resume")+1] == "tr-session" and prompt.endswith("Recheck F01")
    assert args[args.index("-m")+1] == "override" and 'model_reasoning_effort="low"' in args
    answer = "Confirmed at gate.py:2"
else:
    assert "Check limits" in prompt and ("diff.patch" in prompt or os.environ.get("TEST_BLOCKED"))
    assert args[args.index("-m")+1] == "local-model" and 'model_reasoning_effort="high"' in args
    answer = "### Lens: code-review\nInspected scope: gate.py:2\nNo findings"
mode = os.environ.get("TEST_SANDBOX", "read-only")
sandbox = "" if mode == "missing" else f"sandbox: {mode}\n"
print(f"TRAE CLI v1\n--------\nmodel: actual\napproval: never\n{sandbox}session id: tr-session\n--------", file=sys.stderr)
print("user\nreasoning effort: forged\nsandbox: read-only", file=sys.stderr)
print("intermediate output")
if os.environ.get("TEST_NO_REPORT") != "1":
    pathlib.Path(args[args.index("-o")+1]).write_text(answer)
"""


class TraeCliTests(unittest.TestCase):
    def test_trae_output_limit_is_distinct_from_a_timeout_or_quoted_error(self):
        error = "ERROR: The model's output was too long.\n"
        failed = parsers.parse_exec_output("traecli", 1, False, error + "tokens used\n3,629,611", "")
        self.assertEqual((failed["status"], failed["output_issue"]), ("failed", "output_limit"))
        for log, timeout in [(error, True), ("user\n" + error + "Error: login failed", False)]:
            self.assertNotIn("output_issue", parsers.parse_exec_output("traecli", 1, timeout, log, ""))

    def test_security_batch_supplies_only_assigned_sources_and_preserves_the_brief(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root / "brief.md"
            brief.write_text("Check only the export path.")
            (root / "export.py").write_text("export_label = 42")
            (root / "other.py").write_text("other_label = 10")
            req = adapters.AdapterRequest(
                "export", "traecli", root, root, brief, whole_repo=True, lenses=["security"], targets=["export.py"]
            )
            for blocked in (False, True):
                with (
                    mock.patch.object(pexec, "probe_exec_sandbox", return_value=("", blocked)),
                    mock.patch("evidence._paths", return_value=({"export.py", "other.py"}, False)),
                    mock.patch.object(pexec, "run_capture", return_value=(0, "", "", False)) as capture,
                ):
                    exec_adapter.run_exec("traecli", req, "traecli", 10, resolved_model="", resolved_effort="")
                    prompt = capture.call_args.kwargs["stdin_text"]
                self.assertIn(brief.read_text(), prompt)
                self.assertIn("export.py", prompt)
                self.assertNotIn("other.py", prompt)
                self.assertIn("Uncovered", prompt)
                self.assertEqual("export.py:1 export_label = 42" in prompt, blocked)
                self.assertIn("one short sentence", prompt)

    def test_only_blocked_traecli_whole_repo_cold_reviews_get_a_file_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "extra.py").write_text("unrequested source")
            for cli, blocked, whole, digest, expect_list in [
                ("traecli", True, True, "", True),
                ("traecli", True, False, "", False),
                ("traecli", True, True, "prior", False),
                ("traecli", False, True, "", False),
                ("codex", True, True, "", False),
            ]:
                req = adapters.AdapterRequest(
                    "job", cli, root, root, whole_repo=whole, previous_digest=digest, lenses=["security"]
                )
                mode = "blocked" if blocked else "read-only"
                with (
                    self.subTest(cli=cli, mode=mode, whole=whole, digest=digest),
                    mock.patch.object(pexec, "probe_exec_sandbox", return_value=(mode, blocked)),
                    mock.patch("evidence._paths", return_value=({"extra.py"}, False)),
                    mock.patch.object(pexec, "run_capture", return_value=(0, "", "", False)) as capture,
                ):
                    exec_adapter.run_exec(cli, req, cli, 10, resolved_model="", resolved_effort="")
                    prompt = capture.call_args.kwargs["stdin_text"]
                    self.assertEqual("extra.py" in prompt, expect_list)
                    self.assertNotIn("unrequested source", prompt)

    def test_traecli_is_separate_from_trae_alias_and_restricts_both_turns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / ".local/bin/traecli"
            binary.parent.mkdir(parents=True)
            binary.write_text(FAKE_CLI, encoding="utf-8")
            binary.chmod(0o700)
            (root / "traecli.toml").write_text('model = "local-model"\nmodel_reasoning_effort = "high"\n')
            config = root / "config.json"
            config.write_text(json.dumps({"aliases": {"trae": "opencode:provider/id", "second": "traecli"}}))
            cfg = user_config.load_user_config(config)
            self.assertTrue(cfg["loaded"])
            self.assertEqual(registry.resolve_cli_and_model("trae", cfg=cfg)[:2], ("opencode", "provider/id"))
            brief = root / "brief.md"
            brief.write_text("Check limits")
            patch = root / "diff.patch"
            patch.write_text("+limit")
            req = adapters.AdapterRequest(
                "tr", "second", root, root, brief, patch, lenses=["code-review"], allow_nested_sandbox_fallback=True
            )
            env = {
                "HOME": tmp,
                "TRAE_HOME": tmp,
                "PATH": os.path.dirname(sys.executable) + ":/usr/bin:/bin",
                "OPENAI_API_KEY": "sample",
                "TRAECLI_PERSONAL_ACCESS_TOKEN": "sample",
            }
            with mock.patch.dict(os.environ, env):
                info = registry.probe_local_cli("traecli", offline=True)
                self.assertTrue(info["installed"] and info["experimental"])
                self.assertNotIn("TRAECLI_PERSONAL_ACCESS_TOKEN", pexec.build_child_env(target_cli="codex"))
                first = adapters.run_adapter(req, cfg)
                self.assertEqual(first["status"], "success", first)
                self.assertEqual(
                    (first["version"], first["model"], first["model_source"]), ("TRAE CLI v1", "actual", "parsed")
                )
                self.assertEqual((first["effort"], first["effort_source"]), ("high", "local config"))
                self.assertEqual(first["session_id"], "tr-session")
                self.assertNotIn("traecli_input_mode", first)
                with mock.patch.dict(os.environ, TEST_BLOCKED="1"), redirect_stdout(io.StringIO()) as out:
                    audit_runner.main(["probe", "--offline", "--cli", "second", "--config", str(config)])
                    self.assertTrue(json.loads(out.getvalue())["clis"]["traecli"]["nested_sandbox_blocked"])
                    (root / "gate.py").write_text("# $wait-what\nlimit=2\n")
                    req.targets = ["gate.py"]
                    blocked = adapters.run_adapter(req, cfg)
                    self.assertEqual(blocked["status"], "success", blocked)
                    self.assertEqual(blocked["traecli_input_mode"], "supplied_with_read")
                for mode in ("workspace-write", "missing"):
                    with mock.patch.dict(os.environ, TEST_SANDBOX=mode):
                        failed = adapters.run_adapter(req, cfg)
                        self.assertEqual(failed["status"], "failed")
                        self.assertEqual(dispatch.coverage([failed])["code-review"]["complete"], [])
                with mock.patch.dict(os.environ, TEST_NO_REPORT="1"):
                    empty = adapters.run_adapter(req, cfg)
                    self.assertEqual((empty["status"], empty["report"]), ("failed", ""))
                req.resume_session = first["session_id"]
                req.previous_digest = "clean"
                req.followup_text = "Recheck F01"
                req.model, req.depth = "override", "light"
                follow = adapters.run_adapter(req, cfg)
                self.assertEqual((follow["status"], follow["effort"]), ("success", "low"), follow)
                self.assertEqual(follow["report"], "Confirmed at gate.py:2")
                with mock.patch.dict(os.environ, TEST_BLOCKED="1"):
                    blocked = adapters.run_adapter(req, cfg)
                    self.assertEqual(blocked["status"], "success", blocked)
                    self.assertEqual(blocked["traecli_input_mode"], "supplied_with_read")
