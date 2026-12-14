"""Offline checks for shared OpenCode discovery and bounded startup retries."""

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
import models
import opencode_adapter
import process_exec as pexec


class ModelDiscoveryTests(unittest.TestCase):
    def test_names_use_provider_and_nested_segments_without_guessing(self) -> None:
        names = ["router/editor-cn/model", "router/editor-beta/other", "router/my-editor/model"]
        self.assertEqual(models.candidates("editor", names), sorted(names[:2]))
        self.assertEqual(models.candidates("EDITOR-CN", names), names[:1])
        self.assertEqual(models.candidates("router", names), sorted(names))
        self.assertEqual(models.candidates("edit", names), [])
        self.assertEqual(models.candidates("", names), [])
        self.assertEqual(models.candidates(names[0], names), names[:1])
        self.assertEqual(
            models.candidates("router", ["router/model", "router/model", "router/", "router/m\nx"]), ["router/model"]
        )

    def test_shared_catalog_skips_static_and_duplicate_providers(self) -> None:
        static = {"provider": {"static": {"models": {"m": {}}}, "broken": None}}
        self.assertEqual(models.static_names(static), ["static/m"])
        names = ["router/v/a", "router/v/b", "router/v/b", "static/m", "--help/id", ""]
        stdout = 'router/v/a\n{"name":"A"}\nrouter/v/b\n{"name":"B"}\n'
        with mock.patch.object(pexec, "run_bounded_probe", return_value=(0, stdout, "", False)) as probe:
            cache = models.catalog("oc", names, static)
        probe.assert_called_once()
        self.assertEqual(probe.call_args.args[0], ["oc", "models", "router", "--verbose"])
        self.assertEqual(set(cache.entries), {"router/v/a", "router/v/b"})
        self.assertIn("--help", cache.issues)

    def test_discovery_errors_are_specific_and_redacted(self) -> None:
        for outcome, detail in [
            ((124, "", "", True), "timed out"),
            ((1, "", "token=abcdefghijk", False), "exit=1"),
            ((0, "not valid", "", False), "no metadata"),
            ((0, "other/model\n{}\n", "", False), "no metadata"),
            ((0, 'router/m\n{"name":', "", False), "no metadata"),
        ]:
            with self.subTest(detail=detail), mock.patch.object(pexec, "run_bounded_probe", return_value=outcome):
                cache = models.catalog("oc", ["router/m"], {})
                self.assertIn(detail, cache.issues["router"])
                self.assertNotIn("abcdefghijk", cache.issues["router"])

    def test_discovery_reports_decoder_recursion_error(self) -> None:
        # The nesting depth that triggers RecursionError varies across Python versions.
        with (
            mock.patch.object(pexec, "run_bounded_probe", return_value=(0, "router/m\n{}\n", "", False)),
            mock.patch.object(json.JSONDecoder, "raw_decode", side_effect=RecursionError) as decode,
        ):
            cache = models.catalog("oc", ["router/m"], {})
        decode.assert_called_once()
        self.assertIn("no metadata", cache.issues["router"])
        self.assertFalse(cache.entries)

    def run_review(self, attempts, initial: str = "", refresh: str = ""):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            request = adapters.AdapterRequest(
                job_id="m1", cli="opencode", repo_root=root, work_dir=root, lenses=["ripple"]
            )
            with mock.patch.object(pexec, "run_bounded_probe", return_value=(0, initial, "", False)):
                cache = models.catalog("oc", ["router/v/a"], {})

            configs = []

            def stream(cmd, *, out_jsonl, env, **kwargs):
                configs.append(json.loads(env["OPENCODE_CONFIG_CONTENT"]))
                rc, stderr, events = attempts[len(configs) - 1]
                out_jsonl.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
                return rc, stderr, rc == 124

            with (
                mock.patch.object(pexec, "run_bounded_probe", return_value=(0, refresh, "", False)) as probe,
                mock.patch.object(pexec, "get_cli_version", return_value="fake"),
                mock.patch.object(pexec, "run_stream_jsonl", side_effect=stream),
            ):
                result = opencode_adapter.run_opencode(
                    request, "oc", 60, resolved_model="router/v/a", resolved_effort="", local_cfg={}, catalog=cache
                )
            return result, configs, probe.call_count

    def test_preflight_cache_then_refresh_on_model_not_found_once(self) -> None:
        failed = (1, "Model not found: router/v/a", [])
        success = (0, "", [{"type": "text", "text": "review"}, {"type": "step_finish"}])
        for attempt in [failed, (1, "", [{"type": "error", "error": {"name": "ProviderModelNotFoundError"}}])]:
            result, configs, count = self.run_review(
                [attempt, success], 'router/v/a\n{"name":"old"}', 'router/v/a\n{"name":"new"}'
            )
            self.assertEqual(count, 1)
            self.assertEqual([c["provider"]["router"]["models"]["v/a"]["name"] for c in configs], ["old", "new"])
            self.assertEqual(result["status"], "success")
            self.assertEqual(result["retry"]["trigger"], "model_not_found")
            self.assertTrue(any("retry" in note for note in result["anomalies"]))
        result, configs, count = self.run_review([failed, failed])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(count, 1)
        self.assertEqual(len(configs), 2)

    def test_no_retry_after_review_work_timeout_or_unrelated_error(self) -> None:
        for attempt in [
            (1, "permission denied", []),
            (124, "Model not found", []),
            (1, "Model not found", [{"type": "text", "text": "draft"}]),
            (1, "Model not found", [{"type": "step_finish"}]),
            (1, "Model not found", [{"type": "tool_use"}]),
        ]:
            result, configs, count = self.run_review([attempt])
            self.assertEqual(count, 0)
            self.assertEqual(len(configs), 1)
            self.assertNotIn("retry", result)
            self.assertTrue(any("no metadata" in note for note in result["anomalies"]))

    def test_unlisted_builtin_runs_without_provider_patch(self) -> None:
        success = (0, "", [{"type": "text", "text": "review"}, {"type": "step_finish"}])
        result, configs, count = self.run_review([success], 'router/other\n{"name":"B"}')
        self.assertEqual(result["status"], "success")
        self.assertNotIn("provider", configs[0])
        self.assertEqual(count, 0)
        self.assertTrue(any("router/v/a" in note for note in result["anomalies"]))


if __name__ == "__main__":
    unittest.main()
