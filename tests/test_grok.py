"""Offline Grok headless contract regressions."""

from __future__ import annotations

import json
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
import grok_adapter
import process_exec as pexec


class GrokTests(unittest.TestCase):
    def test_inlines_patch_and_limits_tools_on_cold_review_and_follow_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            brief = work / "brief.md"
            patch = work / "diff.patch"
            brief.write_text(f"Check access. Read {patch}", encoding="utf-8")
            patch.write_text("+class Example:", encoding="utf-8")
            req = adapters.AdapterRequest(
                job_id="gk", cli="grok", repo_root=work, work_dir=work, brief_path=brief, diff_path=patch
            )

            def capture(cmd, **kwargs):
                self.assertNotIn("--add-dir", cmd)
                self.assertEqual(cmd[cmd.index("--tools") + 1], "read_file,grep,list_dir")
                self.assertEqual(cmd[cmd.index("--deny") + 1], "MCPTool")
                prompt_path = Path(cmd[cmd.index("--prompt-file") + 1])
                self.assertEqual(prompt_path.parent, work)
                prompt = prompt_path.read_text(encoding="utf-8")
                self.assertNotIn(str(patch), prompt)
                if req.resume_session:
                    self.assertIn("-r", cmd)
                    self.assertIn(req.followup_text, prompt)
                else:
                    self.assertIn("Check access", prompt)
                    self.assertIn("+class Example:", prompt)
                return 0, json.dumps({"result": "See a.py:1", "modelUsage": {"review-build": {}}}), "", False

            with (
                mock.patch("registry.resolve_binary", return_value="grok"),
                mock.patch.object(pexec, "run_capture", side_effect=capture),
                mock.patch.object(pexec, "get_cli_version", return_value="grok 1"),
            ):
                for session in ("", "s1"):
                    req.resume_session = session
                    if session:
                        req.followup_text = "--details about the original claim"
                        req.brief_path = req.diff_path = None
                    result = adapters.run_adapter(req, {}, local_defaults=("default", "", None))
                    self.assertEqual(result["model_source"], "parsed")
                    self.assertEqual(result["model"], "review-build")
                    self.assertEqual(list(work.glob("grok-*.md")), [])

    def test_stop_reason_and_model_provenance(self) -> None:
        payload = {"result": "Partial", "modelUsage": {"a": {}, "b": {}}, "thought": "private"}
        for reason, status in (
            ("cancelled", "cancelled"),
            ("max_tokens", "incomplete"),
            ("end_turn", "success"),
            ("new_reason", "failed"),
        ):
            raw = json.dumps(dict(payload, stopReason=reason))
            parsed = grok_adapter.parse_grok_output(0, False, raw)
            self.assertEqual(parsed["status"], status)
            self.assertEqual(parsed["stop_reason"], reason)
            self.assertEqual(parsed["report"], "Partial")
            self.assertFalse(parsed.get("model"))
            self.assertNotIn("private", str(parsed))
        raw = json.dumps(dict(payload, primaryModelId="b", subtype="error", stopReason="cancelled"))
        parsed = grok_adapter.parse_grok_output(1, False, raw)
        self.assertEqual(parsed["model"], "b")
        self.assertEqual(parsed["status"], "cancelled")
        self.assertEqual(grok_adapter.parse_grok_output(1, True, raw)["status"], "timeout_partial")

    def test_malformed_json_cannot_recover_thought_as_report(self) -> None:
        for raw in ('{"thought":"private', '{"thought":"private"}', '{"thought":"private","usage":{"text":"x"}'):
            parsed = grok_adapter.parse_grok_output(0, False, raw)
            self.assertEqual(parsed["status"], "failed")
            self.assertEqual(parsed["report"], "")
            self.assertNotIn("private", str(parsed))

    def test_help_only_establishes_flag_support(self) -> None:
        help_text = (
            "--cwd --tools --deny --permission-mode --disable-web-search --no-subagents --no-memory --output-format"
        )
        with (
            mock.patch.object(pexec, "get_cli_version", return_value="grok 1"),
            mock.patch.object(pexec, "run_bounded_probe") as run,
        ):
            run.return_value = (0, help_text, "", False)
            info = grok_adapter.probe("grok")
            self.assertEqual(info["flag_support"], "unsupported")
            self.assertIn("--prompt-file", info["missing_flags"])
            run.return_value = (0, help_text + " --prompt-file", "", False)
            info = grok_adapter.probe("grok")
            self.assertEqual(info["flag_support"], "supported")
            self.assertEqual(info["runtime_compatibility"], "unknown")
            run.return_value = (124, "", "", True)
            self.assertEqual(grok_adapter.probe("grok")["flag_support"], "unknown")

    def test_timeout_diagnostics_distinguish_empty_and_truncated_output(self):
        for raw, timed_out, issue in (
            ("", True, "timeout_no_output"),
            ('{"thought":"private', True, "timeout_truncated_output"),
            ("invalid", False, "invalid_json"),
        ):
            parsed = grok_adapter.parse_grok_output(124 if timed_out else 1, timed_out, raw)
            self.assertEqual(parsed["status"], "timeout" if timed_out else "failed")
            self.assertEqual(parsed["output_issue"], issue)
            self.assertIn(issue, parsed["anomalies"][0])
            self.assertNotIn("private", str(parsed))
