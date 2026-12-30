"""Replay structured delivery and recovery without live Reviewers."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/trust-but-verify/scripts"))
import adapters
import dispatch
import isolation  # noqa: F401
import opencode_adapter
import parsers
import registry

GOOD = "### Lens: `security`\n- Inspected scope:\n  - a.py:1\n- No findings"
GAP = "### Lens: ripple\nInspected scope: b.py\n#### Uncovered\nmissing caller"
FINDING = """### Lens: ripple
- Inspected scope: cache.py:3, refresh.py:9
- Review evidence: L3, refresh.py:9 calls cache.py:3. No live host run.
- Findings:
  - [P2] Duplicate refresh
    - Location: cache.py:3
    - Problem: Empty results bypass the cache.
    - Evidence: L3, refresh.py:9 retries on each tick.
    - Target state: Cache empty results.
    - Verification: Assert one lookup on two ticks."""
LIMIT = 24


class DeliveryTests(unittest.TestCase):
    def test_section_states(self):
        report = GOOD + "\n" + GAP + "\n### Lens: code-review\nInspected scope: b.py\n[P1] truncated"
        wanted = {"security": "complete", "ripple": "partial", "code-review": "malformed", "architecture": "missing"}
        self.assertEqual(parsers.lens_coverage(report, list(wanted)), wanted)
        for marker in ("**Uncovered**: missing trace", "- Uncovered: omission", "`Uncovered`：缺少实现"):
            self.assertEqual(parsers.lens_coverage(GOOD + "\n" + marker, ["security"]), {"security": "partial"})

    def test_delivery_with_and_without_required_evidence(self):
        clean = GOOD.replace("No findings", "Review evidence: L3, a.py:1 rejects null. No live run.\nNo findings")
        for suffix, state in (("", "complete"), ("\nUncovered: missing Windows caller", "partial")):
            report = clean + "\n" + FINDING + suffix
            result, calls = self.review(report, "", ["security", "ripple"])
            self.assertEqual((calls, result["status"]), (1, "success"))
            self.assertEqual(result["report"], report)
            self.assertEqual(result["lens_coverage"], {"security": "complete", "ripple": state})
            summary = dispatch.coverage([result])
            self.assertEqual(summary["security"]["complete"], ["demo"])
            self.assertEqual(summary["ripple"]["complete"], ["demo"] if state == "complete" else [])

    def test_ripple_evidence_does_not_replace_the_finding(self):
        scope, finding = FINDING.split("- Findings:")
        evidence = "Cleared: refresh.py:4 validates the caller.\n"
        summary = "Confirmed: Empty results bypass the cache at cache.py:3."
        for outcome, expected in ((summary, "malformed"), ("Findings:" + finding, "complete")):
            report = scope + evidence + outcome
            self.assertEqual(parsers.lens_coverage(report, ["ripple"]), {"ripple": expected})

    def test_gap_cannot_hide_a_truncated_report(self):
        for section in (
            "### Lens: ripple\nUncovered: missing caller",
            FINDING + "\n**Uncovered**",
            FINDING + "\nUncovered:",
            FINDING + "\nUncovered: missing caller\n[P1] truncated",
            FINDING.split("Verification:")[0] + "Uncovered: missing caller",
        ):
            with self.subTest(section=section):
                self.assertEqual(parsers.lens_coverage(section, ["ripple"]), {"ripple": "malformed"})

    def test_salvage_can_deliver_a_gap(self):
        result, calls = self.review(GOOD, GAP, ["security", "ripple"])
        self.assertEqual((calls, result["status"], result["salvage"]["status"]), (2, "success", "success"))
        self.assertEqual(result["lens_coverage"], {"security": "complete", "ripple": "partial"})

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
        for first, lens in ((GOOD, "security"), (GAP, "ripple")):
            result, calls = self.review(first, "", [lens])
            self.assertEqual((calls, result["status"]), (1, "success"))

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

    def test_opencode_salvage_steps_down_xhigh_and_max_effort(self):
        cases = [
            ("xhigh", ["low", "high", "xhigh", "max"], "xhigh", "high", "salvage effort stepped down (xhigh->high)"),
            ("max", ["none", "low", "high", "max"], "max", "high", "salvage effort stepped down (max->high)"),
            ("xhigh", ["low", "medium", "xhigh"], "xhigh", "medium", "salvage effort stepped down (xhigh->medium)"),
            ("xhigh", ["low", "xhigh"], "xhigh", "low", "salvage effort stepped down (xhigh->low)"),
            ("max", ["none", "max"], "max", "none", "salvage effort stepped down (max->none)"),
            ("xhigh", ["Low", "High", "XHigh"], "XHigh", "High", "salvage effort stepped down (XHigh->High)"),
            ("xhigh", ["xhigh", "max"], "xhigh", "xhigh", ""),
            ("xhigh", [], "xhigh", "xhigh", ""),
            ("max", [], "max", "max", ""),
            ("high", ["low", "high", "xhigh"], "high", "high", ""),
            ("low", ["low", "high", "xhigh"], "low", "low", ""),
            ("", ["low", "high", "xhigh"], "", "", ""),
        ]

        def variant_flag(cmd: list[str]) -> str:
            return cmd[cmd.index("--variant") + 1] if "--variant" in cmd else ""

        for req_effort, variants, exp_r1, exp_salvage, exp_note in cases:
            with self.subTest(req_effort=req_effort, variants=variants), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                req = adapters.AdapterRequest(
                    "demo",
                    "opencode",
                    root,
                    root,
                    model="router/m1",
                    effort=req_effort,
                    lenses=["security"],
                )
                seen_cmds: list[list[str]] = []

                def stream(cmd, *, out_jsonl, seen=seen_cmds, **kwargs):
                    seen.append(list(cmd))
                    resumed = "-s" in cmd
                    events = [{"type": "step_finish", "sessionID": "s"}] * (1 if resumed else 4)
                    if resumed:
                        events.append({"type": "text", "part": {"text": GOOD}})
                    out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                    return (0, "", False) if resumed else (124, "", True)

                local_cfg = (
                    {"provider": {"router": {"models": {"m1": {"variants": {v: {} for v in variants}}}}}}
                    if variants
                    else {}
                )
                with (
                    patch("registry.resolve_binary", return_value="mock"),
                    patch("process_exec.get_cli_version", return_value="mock"),
                    patch("process_exec.run_stream_jsonl", side_effect=stream),
                ):
                    result = adapters.run_adapter(
                        req,
                        {},
                        catalog=adapters.models.Catalog(),
                        local_defaults=("", "", local_cfg),
                    )

                self.assertEqual(len(seen_cmds), 2)
                self.assertEqual(variant_flag(seen_cmds[0]), exp_r1)
                self.assertEqual(variant_flag(seen_cmds[1]), exp_salvage)
                self.assertEqual(result["effort"], exp_r1 or "CLI default")
                if exp_salvage:
                    self.assertEqual(result["salvage"].get("effort"), exp_salvage)
                else:
                    self.assertNotIn("effort", result["salvage"])
                if exp_note:
                    self.assertIn(exp_note, result["notes"])
                else:
                    self.assertFalse(any("salvage effort stepped down" in n for n in result["notes"]))

    def test_opencode_reasoning_exhausted_salvage_steps_down_below_round1(self):
        reasoning_err = {
            "type": "error",
            "sessionID": "s",
            "error": {
                "name": "UnknownError",
                "data": {
                    "message": json.dumps(
                        {
                            "message": (
                                "Trae CN: an empty reply (the model answered nothing; try again) — "
                                "cut at its length, the whole output spent on reasoning "
                                "(the request's limit was 16000 tokens: raise max_tokens in the agent, "
                                "or ask for less reasoning)"
                            )
                        }
                    )
                },
            },
        }
        cases = [
            ("high", ["low", "high", "xhigh", "max"], "high", "low", "salvage effort stepped down (high->low)"),
            ("xhigh", ["low", "high", "xhigh", "max"], "xhigh", "low", "salvage effort stepped down (xhigh->low)"),
            ("", ["low", "high", "xhigh", "max"], "", "low", "salvage effort stepped down (CLI default->low)"),
            (
                "high",
                ["low", "medium", "high", "xhigh"],
                "high",
                "medium",
                "salvage effort stepped down (high->medium)",
            ),
            ("xhigh", ["high", "xhigh"], "xhigh", "high", "salvage effort stepped down (xhigh->high)"),
            ("low", ["none", "low", "high"], "low", "none", "salvage effort stepped down (low->none)"),
            ("high", [], "high", "high", ""),
        ]

        def variant_flag(cmd: list[str]) -> str:
            return cmd[cmd.index("--variant") + 1] if "--variant" in cmd else ""

        for req_effort, variants, exp_r1, exp_salvage, exp_note in cases:
            with self.subTest(req_effort=req_effort, variants=variants), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                req = adapters.AdapterRequest(
                    "demo",
                    "opencode",
                    root,
                    root,
                    model="router/m1",
                    effort=req_effort,
                    lenses=["security"],
                )
                seen_cmds: list[list[str]] = []

                def stream(cmd, *, out_jsonl, seen=seen_cmds, **kwargs):
                    seen.append(list(cmd))
                    resumed = "-s" in cmd
                    if resumed:
                        events = [
                            {"type": "step_finish", "sessionID": "s"},
                            {"type": "text", "part": {"text": GOOD}},
                        ]
                        out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                        return 0, "", False
                    events = [{"type": "step_finish", "sessionID": "s"}] * 6 + [reasoning_err]
                    out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                    return 1, "", False

                local_cfg = (
                    {"provider": {"router": {"models": {"m1": {"variants": {v: {} for v in variants}}}}}}
                    if variants
                    else {}
                )
                with (
                    patch("registry.resolve_binary", return_value="mock"),
                    patch("process_exec.get_cli_version", return_value="mock"),
                    patch("process_exec.run_stream_jsonl", side_effect=stream),
                ):
                    result = adapters.run_adapter(
                        req,
                        {},
                        catalog=adapters.models.Catalog(),
                        local_defaults=("", "", local_cfg),
                    )

                self.assertEqual(len(seen_cmds), 2)
                self.assertEqual(result["status"], "success")
                self.assertEqual(result["salvage"]["trigger"], "reasoning_exhausted")
                self.assertEqual(variant_flag(seen_cmds[0]), exp_r1)
                self.assertEqual(variant_flag(seen_cmds[1]), exp_salvage)
                self.assertIn("Keep reasoning brief", seen_cmds[1][-1])
                self.assertEqual(result["effort"], exp_r1 or "CLI default")
                self.assertEqual(result["salvage"].get("effort"), exp_salvage)
                if exp_note:
                    self.assertIn(exp_note, result["notes"])
                else:
                    self.assertFalse(any("salvage effort stepped down" in n for n in result["notes"]))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = adapters.AdapterRequest(
                "demo", "opencode", root, root, model="router/m1", effort="high", lenses=["security"]
            )
            local_cfg = {"provider": {"router": {"models": {"m1": {"variants": {"low": {}, "high": {}}}}}}}

            def fail_salvage(cmd, *, out_jsonl, **kwargs):
                resumed = "-s" in cmd
                events = (
                    [reasoning_err] if resumed else ([{"type": "step_finish", "sessionID": "s"}] * 4 + [reasoning_err])
                )
                out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                return 1, "", False

            with (
                patch("registry.resolve_binary", return_value="mock"),
                patch("process_exec.get_cli_version", return_value="mock"),
                patch("process_exec.run_stream_jsonl", side_effect=fail_salvage),
            ):
                failed = adapters.run_adapter(
                    req, {}, catalog=adapters.models.Catalog(), local_defaults=("", "", local_cfg)
                )
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["salvage"]["trigger"], "reasoning_exhausted")
            self.assertEqual(failed["salvage"]["failure_reason"], "cli_error")

    def test_opencode_non_recoverable_or_zero_step_errors_never_salvage(self):
        cases = [
            ("zero_steps", 0, [{"type": "error", "sessionID": "s", "error": "whole output spent on reasoning"}]),
            (
                "quota_2056",
                4,
                [{"type": "error", "sessionID": "s", "error": "quota exhausted (2056) spent on reasoning"}],
            ),
            ("auth_401", 4, [{"type": "error", "sessionID": "s", "error": "HTTP 401 unauthorized reasoning error"}]),
            (
                "context_limit",
                4,
                [{"type": "error", "sessionID": "s", "error": "maximum context length spent on reasoning"}],
            ),
            ("crash_no_event", 4, []),
        ]
        for label, steps, extra_events in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                req = adapters.AdapterRequest(
                    "demo", "opencode", root, root, model="router/m1", effort="high", lenses=["security"]
                )
                local_cfg = {"provider": {"router": {"models": {"m1": {"variants": {"low": {}, "high": {}}}}}}}

                def stream(cmd, *, out_jsonl, step_count=steps, tail=extra_events, **kwargs):
                    events = [{"type": "step_finish", "sessionID": "s"}] * step_count + list(tail)
                    out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                    return 1, "", False

                with (
                    patch("registry.resolve_binary", return_value="mock"),
                    patch("process_exec.get_cli_version", return_value="mock"),
                    patch("process_exec.run_stream_jsonl", side_effect=stream) as calls,
                ):
                    result = adapters.run_adapter(
                        req, {}, catalog=adapters.models.Catalog(), local_defaults=("", "", local_cfg)
                    )
                self.assertEqual(calls.call_count, 1)
                self.assertEqual(result["status"], "failed")
                self.assertNotIn("salvage", result)
