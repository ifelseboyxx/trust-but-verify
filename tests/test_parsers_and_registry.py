"""Unit tests for registry, user_config, env isolation, and CLI parsers."""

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
import audit_runner
import grok_adapter
import isolation  # noqa: F401
import parsers
import process_exec as pexec
import registry
import user_config


class RegistryAndConfigTests(unittest.TestCase):
    def test_aliases_slow_reviewers_depths_and_timeouts(self) -> None:
        self.assertEqual(registry.canonical_cli("minimax"), "mcode")
        self.assertEqual(registry.canonical_cli("claude"), "claude")
        self.assertTrue(registry.is_slow_reviewer("kimi"))
        self.assertFalse(registry.is_slow_reviewer("opencode", "provider/fast-model"))
        self.assertEqual(registry.lens_budget_for("kimi"), 2)
        self.assertEqual(registry.lens_budget_for("codex"), 4)

        self.assertEqual(registry.resolve_effort("codex", "", "light"), ("low", "explicit"))
        self.assertEqual(registry.resolve_effort("codex", "", "standard"), ("", ""))
        self.assertEqual(registry.resolve_effort("codex", "", "deep"), ("xhigh", "explicit"))

        for cli in ("codex", "claude", "codebuddy", "agy", "mcode"):
            self.assertEqual(registry.resolve_timeout(cli, "", 2, {}, None), (900, "default"))
            self.assertEqual(registry.resolve_timeout(cli, "", 3, {}, None), (1500, "lens_count"))
        for cli in ("grok", "opencode"):
            self.assertEqual(registry.resolve_timeout(cli, "", 1, {}, None), (1500, "cli_default"))

        self.assertEqual(registry.extract_agy_effort_suffix("model-a-medium"), "medium")
        self.assertEqual(registry.extract_agy_effort_suffix("Model A (XHigh)"), "xhigh")
        self.assertEqual(registry.extract_agy_effort_suffix("model-plain"), "")

    def test_optional_user_config_loading_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            empty = user_config.load_user_config(missing)
            self.assertFalse(empty["loaded"])
            self.assertEqual(empty["error"], "")

            cfg_file = Path(tmp) / "config.json"
            cfg_file.write_text(
                json.dumps(
                    {
                        "reviewers": {"codex": {"effort": "high", "timeout_sec": 750}},
                        "aliases": {"slow-oc": "opencode:vendor/slow-tier/model-x"},
                        "slow_model_patterns": ["*/slow-tier/*"],
                        "host_preferred_reviewer": {"codex": "agy"},
                        "default_output_language": "zh-CN",
                    }
                ),
                encoding="utf-8",
            )
            loaded = user_config.load_user_config(cfg_file)
            self.assertTrue(loaded["loaded"])
            self.assertEqual(loaded["error"], "")
            self.assertEqual(
                registry.resolve_cli_and_model("slow-oc", "", loaded),
                ("opencode", "vendor/slow-tier/model-x", "user config"),
            )
            self.assertEqual(
                registry.resolve_cli_and_model("slow-oc", "override/m", loaded),
                ("opencode", "override/m", "explicit"),
            )
            self.assertTrue(registry.is_slow_reviewer("opencode", "vendor/slow-tier/model-x", loaded))
            self.assertEqual(registry.lens_budget_for("opencode", "vendor/slow-tier/model-x", loaded), 2)
            self.assertEqual(registry.resolve_effort("codex", "", "", loaded), ("high", "user config"))
            self.assertEqual(registry.resolve_timeout("codex", "", 3, loaded, None), (750, "user config"))
            self.assertEqual(registry.resolve_timeout("codex", "", 3, loaded, 60), (60, "explicit"))

            bad_file = Path(tmp) / "bad.json"
            bad_file.write_text(json.dumps({"unknown_key": 1}), encoding="utf-8")
            bad = user_config.load_user_config(bad_file)
            self.assertFalse(bad["loaded"])
            self.assertIn("unknown top-level keys", bad["error"])

    def test_fallback_toml_and_minimax_yaml_parsing(self) -> None:
        sample_toml = """
default_model = "vendor/model-a"

[thinking]
effort = "high"

[models."vendor/model-a"]
display_name = "Model A"

[models."vendor/model-b"]
display_name = "Model B"
"""
        parsed = registry._fallback_toml_kv(sample_toml)
        self.assertEqual(parsed["default_model"], "vendor/model-a")
        self.assertEqual(parsed["thinking"]["effort"], "high")
        self.assertEqual(sorted(parsed["models"].keys()), ["vendor/model-a", "vendor/model-b"])

        sample_yaml = """
defaultModel: minimax/Model-A
provider:
  minimax:
    models:
      Model-A:
        thinking:
          effortOptions:
            - low
            - medium
            - high
      Model-B:
        contextWindow: 200000
"""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text(sample_yaml, encoding="utf-8")
            self.assertEqual(registry.mcode_effort_options("minimax/Model-A", cfg), ["low", "medium", "high"])
            self.assertEqual(registry.mcode_effort_options("minimax/Model-B", cfg), [])
            self.assertEqual(
                registry.clamp_effort("xhigh", ["low", "medium", "high"]),
                ("high", "effort clamped (xhigh->high)"),
            )

    def test_registries_consistent_and_env_isolation(self) -> None:
        self.assertEqual(set(registry.PROFILES.keys()), set(adapters.DISPATCH.keys()))
        self.assertEqual(set(registry.PROFILES) | set(registry.CLI_ALIASES), user_config.RESERVED_CLI_NAMES)
        self.assertEqual(tuple(registry.PROFILES.keys()), audit_runner.ALL_CLIS)
        command = [sys.executable, "-B", str(SCRIPTS_DIR / "audit_runner.py"), "probe", "--help"]
        self.assertNotRegex(subprocess.check_output(command, text=True), r"default: all\s+\d+")

        with tempfile.TemporaryDirectory() as tmp:
            rel_dir = Path(tmp) / "rel"
            abs_dir = Path(tmp) / "abs"
            rel_dir.mkdir()
            abs_dir.mkdir()
            for p in (rel_dir / "codex", abs_dir / "codex"):
                p.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
                p.chmod(p.stat().st_mode | stat.S_IXUSR)

            old_cwd = os.getcwd()
            try:
                os.chdir(rel_dir)
                with mock.patch.dict(os.environ, {"PATH": f".:{abs_dir}"}, clear=False):
                    self.assertEqual(registry.resolve_binary("codex"), str((abs_dir / "codex").resolve()))
            finally:
                os.chdir(old_cwd)

        env_vars = {
            "AWS_SECRET_ACCESS_KEY": "aws-secret-val",
            "AWS_PROFILE": "prod-admin",
            "AWS_BEARER_TOKEN_BEDROCK": "bedrock-tok",
            "GITHUB_TOKEN": "ghp_1234567890abcdef",
            "OPENAI_API_KEY": "sk-openai-1234567890",
            "ANTHROPIC_API_KEY": "sk-ant-1234567890",
            "GROK_API_KEY": "sk-grok-keep",
            "PATH": ".:/usr/bin:/bin",
        }
        with mock.patch.dict(os.environ, env_vars, clear=False):
            grok_env = pexec.build_child_env(target_cli="grok")
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", grok_env)
            self.assertNotIn("AWS_PROFILE", grok_env)
            self.assertNotIn("AWS_BEARER_TOKEN_BEDROCK", grok_env)
            self.assertNotIn("GITHUB_TOKEN", grok_env)
            self.assertNotIn("OPENAI_API_KEY", grok_env)
            self.assertNotIn("ANTHROPIC_API_KEY", grok_env)
            self.assertEqual(grok_env.get("GROK_API_KEY"), "sk-grok-keep")
            self.assertNotIn(".", grok_env["PATH"].split(os.pathsep))

            claude_env = pexec.build_child_env(target_cli="claude")
            self.assertEqual(claude_env.get("ANTHROPIC_API_KEY"), "sk-ant-1234567890")
            self.assertNotIn("OPENAI_API_KEY", claude_env)

            # Multi-provider opencode keeps provider API keys while still stripping cloud/deploy tokens.
            oc_env = pexec.build_child_env(target_cli="opencode")
            self.assertEqual(oc_env.get("OPENAI_API_KEY"), "sk-openai-1234567890")
            self.assertEqual(oc_env.get("ANTHROPIC_API_KEY"), "sk-ant-1234567890")
            self.assertNotIn("GITHUB_TOKEN", oc_env)

        redacted = pexec.redact_secrets(
            "Authorization: Bearer abcdef1234567890 api_key=mysecretval ghp_1234567890abcdef"
        )
        self.assertNotIn("abcdef1234567890", redacted)
        self.assertNotIn("mysecretval", redacted)
        self.assertNotIn("ghp_1234567890abcdef", redacted)

    def test_offline_probe_and_agy_readonly_regex(self) -> None:
        with mock.patch("subprocess.run") as run_mock:
            info = registry.probe_local_cli("opencode", offline=True)
            self.assertTrue(info.get("offline"))
            run_mock.assert_not_called()

        def _matches(cmd: str) -> bool:
            proc = subprocess.run(
                ["grep", "-Eq", registry.AGY_READONLY_CMD_REGEX],
                input=cmd + "\n",
                text=True,
                capture_output=True,
                check=False,
            )
            return proc.returncode == 0

        for allowed in (
            "git status",
            "git -C /repo diff HEAD",
            "git diff -- README.md",
            "git diff --stat --oneline -- src/app.py",
            "git log --oneline -n 10 -- README.md",
            "git branch --show-current",
            "git tag -l",
        ):
            self.assertTrue(_matches(allowed), f"should allow: {allowed}")
        for denied in (
            "git branch evil-branch",
            "git branch -D main",
            "git tag v1.0",
            "git diff --output=/tmp/x",
            "git diff --output /tmp/x",
            "git -c core.pager=sh log",
            "sort -o /tmp/evil a.txt",
            "uniq a.txt /tmp/evil",
            "fd -x touch /tmp/evil",
            "sed -n '1w pwn.txt' a.py",
            "rm -rf /tmp/x",
        ):
            self.assertFalse(_matches(denied), f"should deny: {denied}")
        self.assertIn("trust-but-verify-reviewer", registry.KIMI_AGENT_MD)


class ParserTests(unittest.TestCase):
    def test_lens_coverage_requires_scope_and_complete_outcome_per_section(self) -> None:
        report = """### Lens: `code-review`
- Inspected scope: a.py
- No findings
### Lens: security
- Inspected scope: a.py
- [P1] Missing check
  - Location: a.py:3
  - Problem: empty input raises
  - Evidence: L2 a.py:3
  - Target state: reject empty input
  - Verification: exercise empty input
### Lens: reframe
No findings
### Lens: alternatives
Inspected scope: a.py
[P2] Partial
### Lens: archaeology
Inspected scope: a.py
No findings yet
Uncovered: git history unavailable
### Lens: ripple"""
        report += "\n```markdown\n### Lens: ripple\nInspected scope: b.py\nNo findings\n```"
        expected = ["code-review", "security", "reframe", "alternatives", "archaeology", "ripple"]
        self.assertEqual(
            parsers.lens_coverage(report, expected),
            {
                "code-review": "complete",
                "security": "complete",
                "reframe": "malformed",
                "alternatives": "malformed",
                "archaeology": "partial",
                "ripple": "malformed",
            },
        )

    def test_list_fences_exclude_examples_without_hiding_the_next_lens(self) -> None:
        for marker, fence in (("-", "```"), ("*", "~~~"), ("+", "```"), ("1.", "~~~"), ("2)", "```")):
            report = f"""{marker} {fence}markdown
    ### Lens: security
    Inspected scope: a.py
    No findings
    {fence}
### Lens: ripple
Inspected scope: b.py
No findings"""
            with self.subTest(marker=marker):
                self.assertEqual(
                    parsers.lens_coverage(report, ["security", "ripple"]), {"security": "missing", "ripple": "complete"}
                )

    def test_example_and_cut_off_finding_are_not_completed_checks(self) -> None:
        report = """````markdown
```
### Lens: architecture
Inspected scope: a.py
No findings
````
### Lens: ripple
Inspected scope: a.py
No findings
[P1"""
        self.assertEqual(
            parsers.lens_coverage(report, ["architecture", "ripple"]),
            {"architecture": "missing", "ripple": "malformed"},
        )

    def test_codex_sandbox_marker_excludes_timeouts_reports_and_unrelated_errors(self) -> None:
        blocked = "sandbox_apply: Operation not permitted"
        for rc, timed_out, stderr, report in (
            (124, True, blocked, ""),
            (124, True, blocked, "partial"),
            (1, False, blocked, "Existing report"),
            (1, False, "Unknown model", ""),
            (1, False, "workdir: /tmp/seatbelt\nERROR: Unknown model", ""),
            (1, False, "Review landlock support\nERROR: Unknown model", ""),
        ):
            with self.subTest(rc=rc, stderr=stderr, report=report):
                result = parsers.parse_exec_output("codex", rc, timed_out, stderr, report)
                self.assertNotIn("nested_sandbox_blocked", result)

    def test_codex_sandbox_initialization_errors(self) -> None:
        for diagnostic in (
            "sandbox-exec: sandbox_apply: Operation not permitted",
            "bwrap: Creating new namespace failed: Operation not permitted",
            "Failed to initialize Landlock",
            "Seatbelt initialization failed",
        ):
            with self.subTest(diagnostic=diagnostic):
                result = parsers.parse_exec_output("codex", 1, False, diagnostic, "")
                self.assertIs(result.get("nested_sandbox_blocked"), True)

    def test_parse_codex_and_claude_streams(self) -> None:
        stderr = (
            "OpenAI Codex v0.176.0\n"
            "session id: 0199-abc\n"
            "model: example-codex\n"
            "sandbox: read-only\n"
            "reasoning effort: high\n"
        )
        ok = parsers.parse_exec_output("codex", 0, False, stderr, "### Lens: code-review\nNo findings")
        self.assertEqual(ok["status"], "success")
        self.assertEqual(ok["session_id"], "0199-abc")
        self.assertEqual(ok["model"], "example-codex")

        # Self-review mentioning sandbox error with exit_code=0 stays success.
        self_rev = parsers.parse_exec_output(
            "codex",
            0,
            False,
            stderr + "sandbox_apply: Operation not permitted in diff snippet\n",
            "### Lens: security\nNo findings",
        )
        self.assertEqual(self_rev["status"], "success")
        self.assertNotIn("nested_sandbox_blocked", self_rev)
        self.assertEqual(parsers.parse_exec_output("codex", 124, True, stderr, "partial")["status"], "timeout_partial")

        with tempfile.TemporaryDirectory() as tmp:
            stream = Path(tmp) / "claude.jsonl"
            lines = [
                json.dumps({"type": "system", "session_id": "cl-1", "model": "claude-sonnet-example"}),
                json.dumps(
                    {
                        "type": "assistant",
                        "session_id": "cl-1",
                        "message": {
                            "model": "claude-sonnet-example",
                            "content": [
                                {"type": "tool_use", "name": "Read"},
                                {"type": "text", "text": "### Lens: code-review\n发现 UTF-8 中文报告正文"},
                            ],
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "result",
                        "session_id": "cl-1",
                        "num_turns": 2,
                        "total_cost_usd": 0.0123,
                        "usage": {"input_tokens": 500, "output_tokens": 120},
                        "result": "### Lens: code-review\n发现 UTF-8 中文报告正文",
                    }
                ),
            ]
            stream.write_text("\n".join(lines) + "\n", encoding="utf-8")
            cl_ok = parsers.parse_claude_stream(0, False, stream, cli="claude")
            self.assertEqual(cl_ok["status"], "success")
            self.assertEqual(cl_ok["session_id"], "cl-1")
            self.assertEqual(cl_ok["model"], "claude-sonnet-example")
            self.assertEqual(cl_ok["tool_calls"], 1)
            self.assertEqual(cl_ok["usage"]["cost_usd"], 0.0123)
            self.assertIn("UTF-8 中文报告正文", cl_ok["report"])

            cl_to = parsers.parse_claude_stream(124, True, stream, cli="claude")
            self.assertEqual(cl_to["status"], "timeout_partial")

    def test_parse_kimi_agy_mcode_grok_opencode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kimi_stream = Path(tmp) / "kimi.jsonl"
            kimi_stream.write_text(
                "\n".join(
                    [
                        json.dumps({"role": "meta", "type": "system.version", "version": "2.8.1"}),
                        json.dumps({"role": "meta", "type": "session.resume_hint", "session_id": "ks-1"}),
                        json.dumps({"role": "assistant", "tool_calls": [{"id": "1"}], "content": "中文分片"}),
                        json.dumps({"role": "assistant", "content": [{"type": "text", "text": "Final report"}]}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            k_ok = parsers.parse_kimi_stream(0, False, kimi_stream)
            self.assertEqual(k_ok["status"], "success")
            self.assertEqual(k_ok["session_id"], "ks-1")
            self.assertIn("中文分片", k_ok["report"])

            oc_stream = Path(tmp) / "oc.jsonl"
            oc_stream.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "tool_use", "sessionID": "oc-9", "tool": "read", "status": "completed"}),
                        json.dumps({"type": "text", "sessionID": "oc-9", "part": {"text": "Review body"}}),
                        json.dumps(
                            {
                                "type": "step_finish",
                                "sessionID": "oc-9",
                                "part": {"tokens": {"input": 100, "output": 50, "reasoning": 20}, "cost": 0.01},
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            o_ok = parsers.parse_opencode_stream(0, False, oc_stream)
            self.assertEqual(o_ok["status"], "success")
            self.assertEqual(o_ok["usage"]["reasoning_tokens"], 20)

        denied_payload = json.dumps(
            {"status": "SUCCESS", "conversation_id": "c-2", "response": "", "denied_actions": ["run_command"]}
        )
        denied = parsers.parse_agy_output(0, False, denied_payload)
        self.assertEqual(denied["status"], "failed")
        self.assertTrue(any("denied headless actions" in a for a in denied["anomalies"]))

        m_payload = json.dumps(
            {"status": "succeeded", "sessionId": "mc-1", "model": {"providerId": "minimax", "modelId": "M"}}
        )
        m_ok = parsers.parse_mcode_output(0, False, m_payload, "Report body")
        self.assertEqual(m_ok["model"], "minimax/M")

        g_payload = json.dumps({"session_id": "gk-1", "result": "Grok body", "num_turns": 3})
        g_ok = grok_adapter.parse_grok_output(0, False, g_payload)
        self.assertEqual(g_ok["status"], "success")
        self.assertEqual(g_ok["steps"], 3)

    def test_opencode_stream_errors_unwrapped_and_prioritized_above_tool_denials(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            oc_stream = Path(tmp) / "oc-err.jsonl"
            lines = [
                json.dumps({"type": "tool_use", "sessionID": "oc-e", "tool": "read", "error": f"denied #{i}"})
                for i in range(6)
            ]
            lines.append(
                json.dumps(
                    {
                        "type": "error",
                        "sessionID": "oc-e",
                        "error": {
                            "name": "UnknownError",
                            "data": {
                                "message": json.dumps(
                                    {
                                        "message": (
                                            "Trae CN: an empty reply — cut at its length, "
                                            "the whole output spent on reasoning (limit was 16000 tokens)"
                                        )
                                    }
                                )
                            },
                        },
                    }
                )
            )
            oc_stream.write_text("\n".join(lines) + "\n", encoding="utf-8")
            parsed = parsers.parse_opencode_stream(1, False, oc_stream)
            self.assertEqual(parsed["status"], "failed")
            self.assertTrue(parsed["stream_error"])
            self.assertEqual(len(parsed["anomalies"]), 5)
            self.assertTrue(parsed["anomalies"][0].startswith("UnknownError: Trae CN:"))
            self.assertIn("16000 tokens", parsed["anomalies"][0])
            self.assertEqual(len(parsed["stream_errors"]), 1)


if __name__ == "__main__":
    unittest.main()
