"""Replay structured delivery and recovery without live Reviewers."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/trust-but-verify/scripts"))
import adapters
import opencode_adapter
import parsers
import registry

GOOD = "### Lens: `security`\n- Inspected scope:\n  - a.py:1\n- No findings"
GAP = "### Lens: ripple\nInspected scope: b.py\n#### Uncovered\nmissing caller"
LIMIT = 24


class DeliveryTests(unittest.TestCase):
    def test_section_states(self):
        report = GOOD + "\n" + GAP + "\n### Lens: code-review\nInspected scope: b.py\n[P1] truncated"
        wanted = {"security": "complete", "ripple": "partial", "code-review": "malformed", "architecture": "missing"}
        self.assertEqual(parsers.lens_coverage(report, list(wanted)), wanted)
        for marker in ("**Uncovered**", "- Uncovered: omission", "`Uncovered`：缺少实现"):
            self.assertEqual(parsers.lens_coverage(GOOD + "\n" + marker, ["security"]), {"security": "partial"})

    def review(self, first, second, lenses, steps=LIMIT, *, timeout=False, salvage_rc=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = adapters.AdapterRequest("demo", "opencode", root, root, lenses=lenses)

            def stream(cmd, *, out_jsonl, **kwargs):
                resumed = "-s" in cmd
                if resumed:
                    self.assertEqual(kwargs["timeout_sec"], 420)
                    config = json.loads(kwargs["env"]["OPENCODE_CONFIG_CONTENT"])
                    self.assertEqual(config["permission"], {"*": "deny"})
                events = [{"type": "step_finish", "sessionID": "s"}] * (1 if resumed else steps)
                events.append({"type": "text", "part": {"text": second if resumed else first}})
                out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                if resumed:
                    return salvage_rc, "", salvage_rc == 124
                return (124, "", True) if timeout else (0, "", False)

            with (
                patch("registry.resolve_binary", return_value="mock"),
                patch("process_exec.get_cli_version", return_value="mock"),
                patch("process_exec.run_stream_jsonl", side_effect=stream) as calls,
            ):
                result = adapters.run_adapter(req, {}, local_defaults=("", "", {}))
            return result, calls.call_count

    def test_step_limit_uses_report_not_language(self):
        self.assertEqual(opencode_adapter.OPENCODE_BASE_CFG["agent"]["plan"]["steps"], LIMIT)
        for first in ("Reached maximum number of steps", "已达到本 Agent 最大步数"):
            result, calls = self.review(first, GOOD, ["security"])
            self.assertEqual(calls, 2)
            self.assertEqual(result["salvage"]["trigger"], "step_limit")
            self.assertEqual(result["status"], "success")
        for first, lens, status in ((GOOD, "security", "success"), (GAP, "ripple", "incomplete")):
            result, calls = self.review(first, "", [lens])
            self.assertEqual((calls, result["status"]), (1, status))

    def test_failed_recovery_keeps_findings(self):
        result, calls = self.review(GOOD, "Still checking", ["security", "ripple"])
        self.assertEqual(calls, 2)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["lens_coverage"], {"security": "complete", "ripple": "missing"})
        self.assertIn("a.py:1", result["report"])
        result, _ = self.review(GOOD, "Summary follows\n" + GOOD.replace("security", "ripple"), ["security", "ripple"])
        self.assertEqual(result["status"], "success")

    def test_slow_model_timeout(self):
        cfg = {"slow_model_patterns": ["router/slow/*"]}
        self.assertEqual(registry.resolve_timeout("opencode", "router/slow/a", 1, cfg, None), (1800, "slow_reviewer"))
        self.assertEqual(registry.resolve_timeout("kimi", "", 1, {}, None), (1800, "slow_reviewer"))

    def test_progress_only_and_partial_report_recover_once(self):
        for report in ("Reading file.py", GOOD, "### Lens: security\nInspected scope: a.py\n[P2] truncated"):
            lenses = ["security", "ripple"]
            second = GOOD.replace("security", "ripple")
            if report != GOOD:
                second = GOOD + "\n" + second
            result, calls = self.review(report, second, lenses, steps=8, timeout=True)
            self.assertEqual(calls, 2)
            self.assertEqual(result["salvage"]["trigger"], "timeout_partial")
            self.assertEqual(result["status"], "timeout_partial")
            self.assertIn(report, result["report"])
            self.assertEqual(result["lens_coverage"], dict.fromkeys(lenses, "complete"))
        for report, lens in [(GOOD, "security"), (GAP, "ripple")]:
            _, calls = self.review(report, "", [lens], steps=8, timeout=True)
            self.assertEqual(calls, 1)

    def test_normal_early_stop_without_a_verdict(self):
        result, calls = self.review("Checking callers", GOOD, ["security"], steps=8)
        self.assertEqual(calls, 2)
        self.assertEqual(result["salvage"]["trigger"], "incomplete")
        self.assertEqual(result["status"], "success")

    def test_salvage_diagnostics_keep_original_report(self):
        for rc, reason in ((124, "timeout"), (0, "empty_output"), (1, "cli_error")):
            result, calls = self.review(GOOD, "", ["security", "ripple"], steps=8, timeout=True, salvage_rc=rc)
            self.assertEqual(calls, 2)
            self.assertEqual(result["report"], GOOD)
            self.assertEqual(result["salvage"]["failure_reason"], reason)
            self.assertEqual(result["salvage"]["timeout_sec"], 420)
            self.assertEqual(result["timeout_sec"], 1500)
            self.assertEqual(result["timeout_source"], "cli_default")

    def test_clean_verdict_with_separator_but_no_qualifier(self):
        for suffix, expected in [
            ("\n\n---\n", "complete"),
            ("。(无 P1/P2)", "malformed"),
            ("(only P1)\n---", "malformed"),
            ("\n---\nUncovered: caller", "partial"),
        ]:
            self.assertEqual(parsers.lens_coverage(GOOD + suffix, ["security"])["security"], expected)
