"""Whole-repository TRAE Cold review planning, dispatch and retry checks."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "trust-but-verify" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import adapters
import audit_runner
import dispatch
import isolation  # noqa: F401
import registry


class WholeRepoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.brief = self.work / "brief.md"
        self.brief.write_text("Review the whole repository.")
        self.cfg = {"aliases": {"team": "traecli:fast"}}

    def job(self, **fields):
        jobs = self.work / "jobs.json"
        row = {"cli": "team", "brief_path": str(self.brief), "lenses": ["security"], **fields}
        jobs.write_text(json.dumps([row]))
        return audit_runner._load_jobs(jobs, self.work / "repo", self.work)[0]

    def probe(self, **local):
        config = self.work / "config.json"
        config.write_text(json.dumps(self.cfg))
        output = io.StringIO()
        with mock.patch.object(registry, "probe_local_cli", return_value=local), redirect_stdout(output):
            self.assertEqual(
                audit_runner.main(["probe", "--offline", "--cli", "team,codex", "--config", str(config)]), 0
            )
        return json.loads(output.getvalue())["reviewers"]

    def test_flash_whole_repo_effort_only_replaces_an_inherited_xhigh(self):
        model = "DeepSeek-V4.1-Flash"
        self.cfg["aliases"]["team"] = f"traecli:{model}"
        probe = self.probe(local_config_effort="xhigh")["team"]["whole_repo"]
        self.assertEqual((probe["effort"], probe["effort_source"]), ("high", "whole_repo"))
        for fields, local, expected, source in [
            ({}, "xhigh", "high", "whole_repo"),
            ({"depth": "standard"}, "xhigh", "high", "whole_repo"),
            ({"cli": "traecli"}, "xhigh", "high", "whole_repo"),
            ({"depth": "deep"}, "xhigh", "xhigh", "explicit"),
            ({"effort": "xhigh"}, "xhigh", "xhigh", "explicit"),
            ({"whole_repo": False}, "xhigh", "xhigh", "local config"),
            ({"previous_digest": "clean"}, "xhigh", "xhigh", "local config"),
            ({"model": "DeepSeek-Pro"}, "xhigh", "xhigh", "local config"),
            ({}, "medium", "medium", "local config"),
            ({}, "", "", "CLI default"),
        ]:
            with self.subTest(fields=fields, local=local):
                req = self.job(**{"whole_repo": True, **fields})
                fake = mock.Mock(return_value={"report": "", "status": "failed"})
                with (
                    mock.patch.dict(adapters.DISPATCH, traecli=fake),
                    mock.patch.object(registry, "resolve_binary", return_value="fake"),
                ):
                    result = adapters.run_adapter(req, self.cfg, local_defaults=(model, local, None))
                self.assertEqual(fake.call_args.kwargs["resolved_effort"], expected)
                self.assertEqual(result["effort_source"], source)
        self.cfg["reviewers"] = {"traecli": {"effort": "xhigh"}}
        self.assertNotIn("effort", self.probe(local_config_effort="xhigh")["team"]["whole_repo"])

    def check_timeout(self, req, seconds, source):
        report = "### Lens: security\nInspected scope: gate.py:2\nNo findings"
        fake = mock.Mock(return_value={"report": report, "status": "success", "exit_code": 0})
        binary = mock.patch.object(registry, "resolve_binary", return_value="fake")
        with binary, mock.patch.dict(adapters.DISPATCH, {"traecli": fake, "codex": fake}):
            result = adapters.run_adapter(req, self.cfg, local_defaults=("", "", None))
        self.assertEqual(fake.call_args.args[2], seconds)
        self.assertEqual((result["timeout_sec"], result["timeout_source"]), (seconds, source))

    def test_probe_and_execution_share_scope_and_timeout_precedence(self):
        reviewers = self.probe()
        self.assertNotIn("whole_repo", reviewers["codex"])
        team = reviewers["team"]
        self.assertEqual((team["lens_budget"], team["recommended_timeout_sec"]), (4, 900))
        for seconds, source in [(1500, "whole_repo"), (1800, "slow_reviewer"), (1234, "user config")]:
            with self.subTest(source=source):
                if source == "slow_reviewer":
                    self.cfg["slow_model_patterns"] = ["fast"]
                if source == "user config":
                    self.cfg["reviewers"] = {"traecli": {"timeout_sec": seconds}}
                self.assertEqual(
                    self.probe()["team"]["whole_repo"],
                    {"lens_budget": 1, "recommended_timeout_sec": seconds, "timeout_source": source},
                )
                self.check_timeout(self.job(whole_repo=True), seconds, source)
        self.check_timeout(self.job(whole_repo=True, timeout_sec=456), 456, "explicit")

    def test_only_explicit_trae_cold_reviews_get_the_scope_policy(self):
        for fields in (
            {},
            {"whole_repo": False},
            {"whole_repo": True, "cli": "codex", "model": "fast"},
            {"whole_repo": True, "previous_digest": "abc"},
            {"whole_repo": True, "previous_digest": "abc", "resume_session": "abc", "followup_text": "Check F01"},
        ):
            with self.subTest(fields=fields):
                req = self.job(lenses=["security", "ripple"], **fields)
                audit_runner._validate_request_budgets([req], self.cfg)
                self.check_timeout(req, 900, "default")

    def test_preflight_and_adapter_reject_multiple_lenses(self):
        req = self.job(whole_repo=True, lenses=["security", "ripple"])
        with self.assertRaisesRegex(ValueError, "lens budget \\(1\\) for traecli"):
            audit_runner._validate_request_budgets([req], self.cfg)
        with mock.patch.object(registry, "resolve_binary", return_value=None) as resolve:
            result = adapters.run_adapter(req, self.cfg, local_defaults=("", "", None))
        self.assertEqual(result["status"], "failed")
        self.assertIn("lens budget (1)", result["anomalies"][0])
        resolve.assert_not_called()

    def test_security_requires_all_modules_for_model_credit(self):
        def part(name, state, status="success", model="fast"):
            req = self.job(id=name, whole_repo=True, model=model, targets=[name + ".py"])
            return adapters.build_job_result(req, cli="traecli", status=status, lens_coverage={"security": state})

        one = part("export", "complete")
        two = part("badge", "complete")
        complete = dispatch.coverage([one, two])["security"]
        self.assertEqual((complete["models"], complete["count"]), (["fast"], 1))
        for gap in (part("badge", "partial"), part("badge", "missing", "timeout"), part("badge", "complete", "failed")):
            for results in ([one, gap], [gap, one]):
                row = dispatch.coverage(results)["security"]
                self.assertEqual(row["complete"], ["export"])
                self.assertEqual(row["models"], [])
                self.assertEqual(row["count"], 0)
            independent = part("all", "complete", model="other")
            self.assertEqual(dispatch.coverage([one, gap, independent])["security"]["models"], ["other"])

    def test_whole_repo_requires_a_boolean(self):
        for value in ("true", 1, None, []):
            with self.subTest(value=value), self.assertRaisesRegex(TypeError, "whole_repo"):
                self.job(whole_repo=value)

    def test_can_retry_old_jobs_with_new_timeout_but_not_changed_scope(self):
        req = self.job()
        legacy = self.job()
        vars(legacy).pop("whole_repo", None)
        row = adapters.build_job_result(req, cli="traecli", lens_coverage={"security": "missing"})
        row["input_digest"] = dispatch._fingerprint(legacy)
        dispatch.save_checkpoint(self.work, "digest", [req], [row], clean=True)
        retry = self.job(whole_repo=False, timeout_sec=1234)
        self.assertIn(req.job_id, dispatch._load(self.work, "digest", [retry], {req.job_id}))
        with self.assertRaisesRegex(ValueError, "changed since previous run"):
            dispatch._load(self.work, "digest", [self.job(whole_repo=True)], {req.job_id})
