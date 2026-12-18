"""Offline TRAE CLI transport, permission and routing checks."""

from __future__ import annotations

import json
import os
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
import process_exec as pexec
import registry
import user_config

FAKE_CLI = r"""#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[1:]
assert args[:4] == ["--ask-for-approval", "never", "exec", "--sandbox"]
assert args[4] == "read-only" and "--ignore-user-config" in args and "--ignore-rules" in args
assert "--skip-git-repo-check" in args and "danger-full-access" not in str(args)
assert "--add-dir" not in args and args[-1] == "-"
assert "OPENAI_API_KEY" not in os.environ
for feature in ("hooks", "plugins", "multi_agent", "multi_agent_v2", "skill_mcp_dependency_install"):
    assert args[args.index(feature)-1] == "--disable"
prompt = sys.stdin.read()
assert prompt not in args
if "resume" in args:
    assert args[args.index("resume")+1] == "tr-session" and prompt == "Recheck F01"
    assert args[args.index("-m")+1] == "override" and 'model_reasoning_effort="low"' in args
    answer = "Confirmed at gate.py:2"
else:
    assert "Check limits" in prompt and "diff.patch" in prompt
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
