from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "trust-but-verify" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import adapters
import dispatch
import isolation  # noqa: F401
import parsers
import progress
import stream_filters

GOOD_SEC = "### Lens: `security`\n- Inspected scope:\n  - a.py:1\n- No findings"
GOOD_RIP = "### Lens: `ripple`\n- Inspected scope:\n  - b.py:1\n- No findings"


def _variant_flag(cmd: list[str]) -> str:
    return cmd[cmd.index("--variant") + 1] if "--variant" in cmd else ""


class OpenCodeSalvageTests(unittest.TestCase):
    def _run_opencode_case(
        self,
        *,
        stream_fn,
        variants: list[str] = (),
        effort: str = "high",
        lenses: list[str] | None = None,
        resume_session: str = "",
        followup_text: str = "",
        previous_digest: str = "",
    ) -> tuple[dict, list[list[str]], list[tuple[str, dict]]]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = adapters.AdapterRequest(
                "oc-job",
                "opencode",
                root,
                root,
                model="router/m1",
                effort=effort,
                lenses=lenses or ["security"],
                resume_session=resume_session,
                followup_text=followup_text,
                previous_digest=previous_digest,
            )
            seen_cmds: list[list[str]] = []
            events_log: list[tuple[str, dict]] = []

            def wrapped(cmd, *, out_jsonl, phase="running", **kwargs):
                seen_cmds.append(list(cmd))
                progress.notify(phase)
                return stream_fn(cmd, out_jsonl=out_jsonl, **kwargs)

            local_cfg = (
                {"provider": {"router": {"models": {"m1": {"variants": {v: {} for v in variants}}}}}}
                if variants
                else {}
            )
            tok = progress.observer.set(lambda ev, **kw: events_log.append((ev, kw)))
            try:
                with (
                    patch("registry.resolve_binary", return_value="mock"),
                    patch("process_exec.get_cli_version", return_value="mock"),
                    patch("process_exec.run_stream_jsonl", side_effect=wrapped),
                ):
                    result = adapters.run_adapter(
                        req,
                        {},
                        catalog=adapters.models.Catalog(),
                        local_defaults=("", "", local_cfg),
                    )
            finally:
                progress.observer.reset(tok)
            return result, seen_cmds, events_log

    def test_truncated_round_cannot_supply_coverage_or_start_salvage(self) -> None:
        def replay(cmd, *, out_jsonl, truncated_out, **kwargs):
            events = [{"type": "step_finish", "sessionID": "s"}]
            if "-s" in cmd or phase != "salvage":
                events.append({"type": "text", "sessionID": "s", "part": {"text": GOOD_SEC}})
                truncated_out.append(True)
            out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            return 0, "", False

        for phase, lenses in (("first", ["security"]), ("partial", ["security", "ripple"]), ("salvage", ["security"])):
            with self.subTest(phase=phase):
                result, cmds, _ = self._run_opencode_case(stream_fn=replay, lenses=lenses)
                self.assertEqual(len(cmds), 2 if phase == "salvage" else 1)
                self.assertEqual(dispatch.coverage([result])["security"]["complete"], [])
                self.assertEqual(result.get("salvage", result)["status"], "failed")

    def test_unavailable_bash_loop_replays_only_with_read_evidence_and_unfinished_cold_lenses(self) -> None:
        def tool(name, status="completed", **inputs):
            state = {"status": status, "input": inputs, "output": "PRIVATE"}
            return {"type": "tool_use", "sessionID": "s", "part": {"tool": name, "state": state}}

        reason = "Model tried to call unavailable tool 'bash'. Available tools: PRIVATE"
        invalid = tool("invalid", tool="bash", error=reason, command="PRIVATE")
        step = {"type": "step_finish", "sessionID": "s"}
        message = "The user rejected permission to use this specific tool call."
        denial = {
            "type": "error",
            "sessionID": "s",
            "error": {"name": "UnknownError", "data": {"message": message}},
        }
        quota = dict(denial, error={"name": "APIError", "message": "HTTP 429 quota exceeded"})
        report = {"type": "text", "sessionID": "s", "part": {"text": GOOD_SEC}}
        loop = [invalid, invalid, denial]
        baseline = [tool("read")] + [step] * 13
        question = "Re-check a.py:12"

        def replay(cmd, *, out_jsonl, transform, env, **kwargs):
            if "-s" in cmd and not options.get("resume_session"):
                self.assertEqual(cmd[cmd.index("-s") + 1], "s")
                self.assertEqual(json.loads(env["OPENCODE_CONFIG_CONTENT"])["permission"], {"*": "deny"})
                self.assertTrue(cmd[-1].endswith("Lens IDs: security"))
                events = [step, report]
                code = 0
            else:
                events = trace
                code = rc
            stream = "\n".join(transform(json.dumps(e)) for e in events)
            self.assertNotIn("PRIVATE", stream)
            out_jsonl.write_text(stream, encoding="utf-8")
            return code, "", False

        for label, trace, rc, options, recover in (
            ("empty", baseline + loop, 1, {}, True),
            (
                "partial",
                [tool("grep"), step, dict(report, part={"text": GOOD_RIP})] + loop,
                1,
                {"lenses": ["ripple", "security"]},
                True,
            ),
            ("no evidence", [step] + loop, 1, {}, False),
            ("failed read", [tool("read", "error"), step] + loop, 1, {}, False),
            ("direct denial", baseline + [denial], 1, {}, False),
            ("one invalid", baseline + [invalid, denial], 1, {}, False),
            ("different steps", baseline + [invalid, step, invalid, denial], 1, {}, False),
            ("different session", baseline + [invalid, dict(invalid, sessionID="t"), denial], 1, {}, False),
            ("other invalid", baseline + [tool("invalid", tool="bash"), invalid, denial], 1, {}, False),
            ("mixed errors", baseline + [quota] + loop, 1, {}, False),
            ("later event", baseline + loop + [step], 1, {}, False),
            ("other exit", baseline + loop, 2, {}, False),
            ("complete", baseline + [report] + loop, 1, {}, False),
            ("digest", baseline + loop, 1, {"previous_digest": "prior report"}, False),
            ("resumed", baseline + loop, 1, {"resume_session": "s", "followup_text": question}, False),
        ):
            with self.subTest(label=label):
                result, commands, _ = self._run_opencode_case(stream_fn=replay, **options)
                self.assertEqual(len(commands), 2 if recover else 1)
                if recover:
                    self.assertEqual(result["salvage"]["trigger"], "unavailable_tool_loop")
                    self.assertEqual(result["exit_code"], 1)
                    self.assertEqual(result["status"], "success")
                    self.assertIn(message, str(result["anomalies"]))
                    self.assertIn("unavailable: bash", str(result["anomalies"]))
                else:
                    self.assertEqual(result["status"], "failed")
                if options.get("resume_session"):
                    self.assertTrue(commands[0][-1].endswith(question))
                self.assertIn("read, grep", commands[0][-1])
                self.assertIn("bash", commands[0][-1].lower())

    def test_stream_error_with_exit_zero_fails_and_salvage_stream_error_is_caught(self) -> None:
        auth_err = {
            "type": "error",
            "sessionID": "s",
            "error": {"name": "AuthError", "message": "HTTP 401 unauthorized"},
        }
        reasoning_err = {
            "type": "error",
            "sessionID": "s",
            "error": {"name": "UnknownError", "message": "whole output spent on reasoning"},
        }

        def auth_rc0(cmd, *, out_jsonl, **kwargs):
            events = [
                {"type": "step_finish", "sessionID": "s"},
                {"type": "text", "part": {"text": GOOD_SEC}},
                auth_err,
            ]
            out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            return 0, "", False

        res, cmds, _ = self._run_opencode_case(stream_fn=auth_rc0, variants=["low", "high"])
        self.assertEqual(len(cmds), 1)
        self.assertEqual(res["status"], "failed")
        self.assertNotIn("salvage", res)

        def rc0_both_err(cmd, *, out_jsonl, **kwargs):
            resumed = "-s" in cmd
            if resumed:
                events = [
                    {"type": "step_finish", "sessionID": "s"},
                    {"type": "text", "part": {"text": GOOD_RIP}},
                    reasoning_err,
                ]
            else:
                events = [
                    {"type": "step_finish", "sessionID": "s"},
                    {"type": "text", "part": {"text": GOOD_SEC}},
                    reasoning_err,
                ]
            out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            return 0, "", False

        failed, cmds2, _ = self._run_opencode_case(
            stream_fn=rc0_both_err, variants=["low", "high"], lenses=["security", "ripple"]
        )
        self.assertEqual(len(cmds2), 2)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["salvage"]["failure_reason"], "cli_error")

    def test_error_unwrapping_fallbacks_nested_json_long_prefix_and_recursion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "fallback.jsonl"
            p1.write_text(
                json.dumps(
                    {
                        "type": "error",
                        "sessionID": "s",
                        "error": {
                            "name": "APIError",
                            "data": {"statusCode": 500},
                            "message": "cut at its length, whole output spent on reasoning",
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            parsed1 = parsers.parse_opencode_stream(1, False, p1)
            self.assertEqual(parsed1["anomalies"][0], "APIError: cut at its length, whole output spent on reasoning")

            p1b = root / "whitespace_fallback.jsonl"
            p1b.write_text(
                json.dumps(
                    {
                        "type": "error",
                        "sessionID": "s",
                        "error": {
                            "name": "APIError",
                            "data": {"message": "   "},
                            "message": json.dumps({"message": "  ", "error": {"message": "nested fallback"}}),
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            parsed1b = parsers.parse_opencode_stream(1, False, p1b)
            self.assertEqual(parsed1b["anomalies"][0], "APIError: nested fallback")

            prefix = "x" * 280
            nested_msg = json.dumps({"error": {"message": f"{prefix} whole output spent on reasoning"}})
            p2 = root / "nested.jsonl"
            p2.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "step_finish", "sessionID": "s"}),
                        json.dumps(
                            {
                                "type": "error",
                                "sessionID": "s",
                                "error": {"name": "GatewayError", "data": {"message": nested_msg}},
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            parsed2 = parsers.parse_opencode_stream(1, False, p2)
            self.assertEqual(len(parsed2["anomalies"][0]), 260)
            self.assertIn("whole output spent on reasoning", parsed2["stream_errors"][0])

            def long_err_stream(cmd, *, out_jsonl, **kwargs):
                if "-s" in cmd:
                    events = [{"type": "step_finish", "sessionID": "s"}, {"type": "text", "part": {"text": GOOD_SEC}}]
                    out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                    return 0, "", False
                events = [
                    {"type": "step_finish", "sessionID": "s"},
                    {
                        "type": "error",
                        "sessionID": "s",
                        "error": {"name": "GatewayError", "data": {"message": nested_msg}},
                    },
                ]
                out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                return 1, "", False

            res, cmds, _ = self._run_opencode_case(stream_fn=long_err_stream, variants=["low", "high"])
            self.assertEqual(len(cmds), 2)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["salvage"]["trigger"], "reasoning_exhausted")

            deep = "[" * 1500 + "]" * 1500
            self.assertIsNone(stream_filters._parse_json_line(deep))
            self.assertIsNone(stream_filters.strip_kimi_line(deep))
            self.assertEqual(parsers.extract_json_object(deep), {})
            with patch.object(stream_filters.json, "loads", side_effect=RecursionError("max depth")):
                self.assertIsNone(stream_filters._parse_json_line('{"type":"text"}'))
            with patch.object(stream_filters.json, "dumps", side_effect=RecursionError("max depth")):
                self.assertIsNone(stream_filters.strip_kimi_line('{"role":"assistant","content":"ok"}'))
            p3 = root / "deep_err.jsonl"
            p3.write_text(
                json.dumps({"type": "error", "sessionID": "s", "error": {"name": "Err", "message": "{" + deep}}) + "\n",
                encoding="utf-8",
            )
            parsed3 = parsers.parse_opencode_stream(1, False, p3)
            self.assertTrue(parsed3["stream_error"])
            self.assertTrue(parsed3["anomalies"][0].startswith("Err:"))
            with patch.object(parsers.json, "loads", side_effect=RecursionError("max depth")):
                parsed_rec = parsers.parse_opencode_stream(1, False, p3)
            self.assertEqual(parsed_rec["status"], "failed")

    def test_salvage_effort_edge_cases_and_numeric_token_counts(self) -> None:
        cases = [
            ("max", ["high", "xhigh", "max"], "max", "high", "salvage effort stepped down (max->high)"),
            ("max", ["xhigh", "max"], "max", "xhigh", "salvage effort stepped down (max->xhigh)"),
            ("none", ["none", "low"], "none", "none", ""),
            ("low", ["low", "high"], "low", "low", ""),
            ("", ["high", "xhigh"], "", "", ""),
            ("custom", ["low", "custom"], "custom", "low", "salvage effort stepped down (custom->low)"),
        ]
        token_err = {
            "type": "error",
            "sessionID": "s",
            "error": "\x1b[31mcut at its length, whole output spent on reasoning (2056 tokens, 401 cached)\x1b[0m",
        }
        for effort, variants, exp_r1, exp_s, exp_note in cases:
            with self.subTest(effort=effort, variants=variants):

                def stream(cmd, *, out_jsonl, **kwargs):
                    if "-s" in cmd:
                        events = [
                            {"type": "step_finish", "sessionID": "s"},
                            {"type": "text", "part": {"text": GOOD_SEC}},
                        ]
                        out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                        return 0, "", False
                    events = [{"type": "step_finish", "sessionID": "s"}, token_err]
                    out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                    return 1, "", False

                res, cmds, _ = self._run_opencode_case(stream_fn=stream, variants=variants, effort=effort)
                self.assertEqual(len(cmds), 2)
                self.assertEqual(res["status"], "success")
                self.assertEqual(_variant_flag(cmds[0]), exp_r1)
                self.assertEqual(_variant_flag(cmds[1]), exp_s)
                if exp_s:
                    self.assertEqual(res["salvage"].get("effort"), exp_s)
                else:
                    self.assertNotIn("effort", res["salvage"])
                if exp_note:
                    self.assertIn(exp_note, res["notes"])
                else:
                    self.assertFalse(any("salvage effort stepped down" in n for n in res["notes"]))

        for err_msg in (
            "HTTP/1.1 403 spent on reasoning",
            "status_code=429 spent on reasoning",
            "error code: 2056 spent on reasoning",
            "provider failure (2056) spent on reasoning",
        ):
            with self.subTest(err_msg=err_msg):

                def blocked(cmd, *, out_jsonl, msg=err_msg, **kwargs):
                    events = [
                        {"type": "step_finish", "sessionID": "s"},
                        {"type": "error", "sessionID": "s", "error": msg},
                    ]
                    out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                    return 1, "", False

                res, cmds, _ = self._run_opencode_case(stream_fn=blocked, variants=["low", "high"])
                self.assertEqual(len(cmds), 1)
                self.assertEqual(res["status"], "failed")
                self.assertNotIn("salvage", res)

    def test_partial_report_followup_progress_and_coverage_contract(self) -> None:
        reasoning_err = {
            "type": "error",
            "sessionID": "s",
            "error": {"name": "UnknownError", "message": "reasoning hit output limit"},
        }

        def partial_cold(cmd, *, out_jsonl, **kwargs):
            if "-s" in cmd:
                events = [
                    {"type": "step_finish", "sessionID": "s", "part": {"tokens": {"input": 5, "output": 10}}},
                    {"type": "text", "part": {"text": GOOD_RIP}},
                ]
                out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                return 0, "", False
            events = [
                {"type": "step_finish", "sessionID": "s", "part": {"tokens": {"input": 20, "output": 30}}},
                {"type": "text", "part": {"text": GOOD_SEC}},
                reasoning_err,
            ]
            out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            return 1, "", False

        res, cmds, evs = self._run_opencode_case(
            stream_fn=partial_cold, variants=["low", "high"], lenses=["security", "ripple"]
        )
        self.assertEqual(len(cmds), 2)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["lens_coverage"], {"security": "complete", "ripple": "complete"})
        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["salvage"]["exit_code"], 0)
        self.assertEqual(res["usage"]["scope"], "round1+salvage")
        self.assertEqual(res["usage"]["input_tokens"], 25)
        self.assertNotIn("stream_errors", res)
        self.assertNotIn("stream_error", res)
        self.assertIn("salvaging", [ev for ev, _ in evs])
        cov = dispatch.coverage([res])
        self.assertEqual(cov["security"]["complete"], ["oc-job"])
        self.assertEqual(cov["ripple"]["complete"], ["oc-job"])

        def followup_empty(cmd, *, out_jsonl, **kwargs):
            if len(cmds_seen) >= 1:
                events = [
                    {"type": "step_finish", "sessionID": "s"},
                    {"type": "text", "part": {"text": "Confirmed at a.py:12."}},
                ]
                out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
                return 0, "", False
            cmds_seen.append(cmd)
            events = [{"type": "step_finish", "sessionID": "s"}, reasoning_err]
            out_jsonl.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            return 1, "", False

        cmds_seen: list[list[str]] = []
        f_res, f_cmds, _ = self._run_opencode_case(
            stream_fn=followup_empty,
            variants=["low", "high"],
            resume_session="s",
            followup_text="Re-check a.py:12",
            previous_digest="a" * 64,
        )
        self.assertEqual(len(f_cmds), 2)
        self.assertEqual(f_res["status"], "success")
        self.assertEqual(_variant_flag(f_cmds[1]), "low")
        self.assertIn("Keep reasoning brief", f_cmds[1][-1])
        self.assertIn("Answer the Follow-up directly", f_cmds[1][-1])

    def test_agy_and_mcode_internal_timeouts_classify_as_timeout(self) -> None:
        agy_empty = parsers.parse_agy_output(124, False, "")
        self.assertEqual(agy_empty["status"], "timeout")
        self.assertTrue(any("timed out" in a for a in agy_empty["anomalies"]))

        agy_partial = parsers.parse_agy_output(
            0, False, json.dumps({"status": "timeout", "response": GOOD_SEC, "conversation_id": "c1"})
        )
        self.assertEqual(agy_partial["status"], "timeout_partial")
        self.assertEqual(agy_partial["report"], GOOD_SEC)

        mcode_partial = parsers.parse_mcode_output(
            0, False, json.dumps({"status": "timed_out", "sessionId": "m1"}), GOOD_SEC
        )
        self.assertEqual(mcode_partial["status"], "timeout_partial")
        self.assertEqual(mcode_partial["report"], GOOD_SEC)

        mcode_empty = parsers.parse_mcode_output(124, False, "{}", "")
        self.assertEqual(mcode_empty["status"], "timeout")


if __name__ == "__main__":
    unittest.main()
