"""Dispatch contracts with real local subprocesses and no model traffic."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[1] / "skills/trust-but-verify/scripts"
sys.path.insert(0, str(SCRIPTS))
import audit_runner
import isolation  # noqa: F401


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "file").write_text("src")
        self.work = self.root / "work"
        self.args = ["--repo", str(self.repo), "--work-dir", str(self.work)]
        self.call(0, "prepare", *self.args)
        self.jobs = self.work / "jobs.json"
        self.output = self.root / "out.json"
        self.run_args = [
            "run",
            *self.args,
            "--jobs",
            str(self.jobs),
            "--out",
            str(self.output),
            "--config",
            str(self.root / "none"),
        ]
        self.entries = []
        for name in ("slow", "fast", "repeat"):
            brief = self.work / (name + ".md")
            brief.write_text(name)
            self.entries.append(
                {
                    "cli": "grok",
                    "id": name,
                    "lenses": ["security"],
                    "brief_path": str(brief),
                    "model": ("beta" if name == "slow" else "alpha"),
                    "timeout_sec": 5400,
                }
            )
        self.jobs.write_text(json.dumps(self.entries))
        self.binary = self.root / "grok"
        self.binary.write_text("""#!/usr/bin/env python3
import json,os,pathlib,sys,time
if "--version" in sys.argv:
    print("fake");sys.exit(0)
root=pathlib.Path(__file__).parent
name=pathlib.Path(sys.argv[sys.argv.index("--prompt-file")+1]).read_text().splitlines()[-1]
(root/name).write_text("ran")
if name=="slow" and (root/"block").exists():
    time.sleep(15)
if name=="slow" and not (root/"fixed").exists():
    print(json.dumps({"text":"unfinished"}));sys.exit(0)
print(json.dumps({"text":"### Lens: security\\nInspected scope: file:1\\nNo findings"}))
""")
        self.binary.chmod(0o700)

    def call(self, expected, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit_runner.main(list(args)), expected)
        return json.loads(out.getvalue() or "{}")

    def test_rerun_and_coverage(self):
        with (
            patch("registry.resolve_binary", return_value=str(self.binary)),
            patch("registry.probe_local_cli", return_value={}),
        ):
            first = self.call(0, *self.run_args)
            self.assertEqual(first, json.loads(self.output.read_text()))
            self.assertEqual(
                set(first),
                {"repo_root", "work_dir", "cleaned_up", "workdir_retained_reason", "baseline", "results", "coverage"},
            )
            self.assertEqual(first["results"][0]["missing_lenses"], ["security"])
            self.assertEqual(first["results"][0]["status"], "incomplete")
            self.assertEqual(first["coverage"]["security"]["count"], 1)
            self.assertTrue(first["coverage"]["security"]["single_model"])
            (self.root / "fast").unlink()
            (self.root / "fixed").touch()
            self.call(1, *self.run_args, "--only", "unknown")
            again = self.call(0, *self.run_args, "--only", "slow")
            self.assertFalse((self.root / "fast").exists())
            self.assertEqual(again["results"][1:], first["results"][1:])
            self.assertEqual(again["coverage"]["security"]["count"], 2)
            self.assertEqual(again["results"][0]["attempts"][0]["status"], "incomplete")
            self.assertEqual(again, json.loads(self.output.read_text()))

    def test_timeout_changes_and_parallel_selective_reruns(self):
        with (
            patch("registry.resolve_binary", return_value=str(self.binary)),
            patch("registry.probe_local_cli", return_value={}),
        ):
            first = self.call(0, *self.run_args)
            (self.root / "repeat").unlink()
            for entry in self.entries:
                entry["timeout_sec"] = 1500
            self.jobs.write_text(json.dumps(self.entries))
            for ids in ("slow,", "slow,slow", "slow,unknown", ""):
                self.call(1, *self.run_args, "--only", ids)
            one = self.call(0, *self.run_args, "--only", "slow")
            self.assertEqual(one["results"][1:], first["results"][1:])
            (self.root / "fixed").touch()
            again = self.call(0, *self.run_args, "--only", "fast,slow")
            slow, fast, repeat = again["results"]
            self.assertEqual([slow["id"], fast["id"]], ["slow", "fast"])
            self.assertEqual(repeat, first["results"][2])
            self.assertFalse((self.root / "repeat").exists())
            self.assertEqual(slow["status"], "success")
            self.assertEqual([r["timeout_sec"] for r in slow["attempts"]], [5400, 1500])
            self.assertEqual(fast["attempts"], [first["results"][1]])
            self.assertEqual((fast["timeout_sec"], fast["timeout_source"]), (1500, "explicit"))
            self.assertEqual(again, json.loads(self.output.read_text()))

    def test_selected_input_change_is_not_a_timeout_retry(self):
        with (
            patch("registry.resolve_binary", return_value=str(self.binary)),
            patch("registry.probe_local_cli", return_value={}),
        ):
            first = self.call(0, *self.run_args)
            self.entries[0]["model_source"] = "user config"
            self.jobs.write_text(json.dumps(self.entries))
            self.call(1, *self.run_args, "--only", "slow")
            del self.entries[0]["model_source"]
            self.entries[0]["model"] = "replacement"
            self.jobs.write_text(json.dumps(self.entries))
            self.call(1, *self.run_args, "--only", "slow")
            self.assertEqual(first, json.loads(self.output.read_text()))

    def test_rerun_refuses_dirty_workspace(self):
        with (
            patch("registry.resolve_binary", return_value=str(self.binary)),
            patch("registry.probe_local_cli", return_value={}),
        ):
            self.call(0, *self.run_args)
            (self.repo / "file").write_text("changed")
            (self.root / "slow").unlink()
            self.call(3, *self.run_args, "--only", "slow")
            self.assertFalse((self.root / "slow").exists())

    def test_reject_unverified_checkpoint_and_changed_peer_brief(self):
        with (
            patch("registry.resolve_binary", return_value=str(self.binary)),
            patch("registry.probe_local_cli", return_value={}),
        ):
            self.call(0, *self.run_args)
            (self.root / "slow").unlink()
            brief = self.work / "fast.md"
            brief.write_text("new input")
            self.call(1, *self.run_args, "--only", "slow")
            brief.write_text("fast")
            checkpoint = self.work / ".review-results.json"
            stored = json.loads(checkpoint.read_text())
            stored["clean"] = False
            checkpoint.write_text(json.dumps(stored))
            self.call(1, *self.run_args, "--only", "slow")
            self.assertFalse((self.root / "slow").exists())

    def test_dispatch_shares_one_catalog(self):
        for job in self.entries:
            job.update(cli="opencode", model="provider/" + job["id"])
        self.jobs.write_text(json.dumps(self.entries))

        def stream(cmd, *, out_jsonl, **kwargs):
            rows = [
                {"type": "step_finish"},
                {"type": "text", "text": "### Lens: security\nInspected scope: file\nNo findings"},
            ]
            out_jsonl.write_text("\n".join(map(json.dumps, rows)))
            return 0, "", False

        with (
            patch("registry.resolve_binary", return_value="mock"),
            patch("opencode_adapter.read_opencode_config", return_value={}),
            patch("process_exec.run_bounded_probe", return_value=(0, "", "", "")) as probe,
            patch("process_exec.run_stream_jsonl", side_effect=stream),
            patch("process_exec.get_cli_version", return_value="mock"),
        ):
            data = self.call(0, *self.run_args)
        probe.assert_called_once()
        self.assertEqual(data["coverage"]["security"]["count"], 3)

    def test_cancel_only_live_job(self):
        (self.root / "block").touch()
        env = dict(os.environ, HOME=str(self.root), PATH=str(self.root) + os.pathsep + os.environ["PATH"])
        cmd = [sys.executable, "-B", str(SCRIPTS / "audit_runner.py"), *self.run_args]
        with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            try:
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline and proc.poll() is None:
                    if (self.root / "slow").exists() and self.output.exists():
                        break
                    time.sleep(0.02)
                if proc.poll() is not None:
                    self.fail(proc.communicate())
                self.assertIsNone(json.loads(self.output.read_text())["baseline"]["clean"])
                status_args = ["status", "--work-dir", str(self.work)]
                live = self.call(0, *status_args, "--wait", "2")
                self.assertEqual(live["state"], "running")
                self.assertEqual(live["batches"][0]["status"], "running")
                self.assertTrue(live["batches"][0]["started"])
                self.assertNotIn("report", json.dumps(live))
                self.call(0, "cancel", "--work-dir", str(self.work), "--only", "slow")
                out, err = proc.communicate(timeout=5)
                self.assertEqual(proc.returncode, 0, err)
                result = json.loads(out)
                self.assertTrue(result["baseline"]["clean"])
                self.assertEqual([r["status"] for r in result["results"]], ["cancelled", "success", "success"])
                done = self.call(0, *status_args, "--since", live["revision"], "--wait", "2")
                self.assertEqual(done["state"], "finished")
                self.assertEqual([r["status"] for r in done["batches"]], ["cancelled", "success", "success"])
                self.assertIn("slow started", err)
                self.call(1, "cancel", "--work-dir", str(self.work), "--only", "slow")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def probe(self, names, *, offline=False):
        args = ["probe", "--cli", names, "--config", str(self.root / "probe.json")]
        if offline:
            args.append("--offline")
        with (
            patch("pathlib.Path.home", return_value=self.root),
            patch("registry.resolve_binary", return_value="fake"),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            data = self.call(0, *args)
        self.assertEqual(errors.getvalue(), "")
        return data

    def configure(self, **fields):
        config = self.root / ".config/opencode/opencode.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps(fields), encoding="utf-8")

    def test_offline_alias_candidates_and_ambiguity(self):
        self.configure(provider={"route": {"models": {"vendor-cn/one": {}, "team/a": {}, "team/b": {}}}})
        with patch("process_exec.run_bounded_probe") as probe:
            data = self.probe("vendor,team,absent", offline=True)
        probe.assert_not_called()
        self.assertEqual(data["user_config"], {"loaded": False})
        self.assertEqual(data["reviewers"]["vendor"]["model"], "route/vendor-cn/one")
        self.assertEqual(data["reviewers"]["vendor"]["status"], "resolved")
        self.assertEqual(
            data["reviewers"]["team"], {"status": "ambiguous", "candidates": ["route/team/a", "route/team/b"]}
        )
        self.assertEqual(data["reviewers"]["absent"], {"status": "not_found", "candidates": []})
        self.assertNotIn("available_models", data["clis"]["opencode"])

    def test_matching_small_model_resolves_only_named_reviewer(self):
        self.configure(model="route/vendor-cn/main", small_model="route/team/flash")
        names = "route/team/deep-model\nroute/team/flash\nroute/vendor-cn/main\nroute/vendor-cn/second\nunused/other"
        with patch("process_exec.run_bounded_probe", return_value=(0, names, "", False)) as listing:
            data = self.probe("minimax,vendor,kimi,team,opencode,route/team/deep-model")
        listing.assert_called_once()
        reviewers = data["reviewers"]
        self.assertEqual(reviewers["team"]["model"], "route/team/flash")
        self.assertEqual(reviewers["team"]["model_source"], "opencode.small_model")
        self.assertEqual(reviewers["team"]["recommended_timeout_sec"], 1500)
        self.assertEqual(reviewers["kimi"]["recommended_timeout_sec"], 1800)
        self.assertEqual(reviewers["minimax"]["recommended_timeout_sec"], 900)
        self.assertEqual(reviewers["vendor"]["model"], "route/vendor-cn/main")
        self.assertEqual(reviewers["opencode"]["model"], "")
        self.assertEqual(reviewers["route/team/deep-model"]["model"], "route/team/deep-model")
        self.assertNotIn("unused/other", json.dumps(data))
        self.assertTrue(all("available_models" not in info for info in data["clis"].values()))

    def test_configured_alias_precedes_model_discovery(self):
        self.configure(model="route/vendor-cn/main", small_model="route/team/flash")
        (self.root / "probe.json").write_text(json.dumps({"aliases": {"team": "opencode:route/team/custom"}}))
        data = self.probe("team", offline=True)
        self.assertTrue(data["user_config"]["loaded"])
        self.assertEqual(data["reviewers"]["team"]["model"], "route/team/custom")
        self.assertEqual(data["reviewers"]["team"]["model_source"], "user config")

    def test_probe_model_sources_survive_dispatch_until_reviewer_reports_a_model(self):
        self.configure(
            model="route/main/one",
            small_model="route/team/flash",
            provider={"route": {"models": {"other/one": {}}}},
        )
        config = self.root / "probe.json"
        config.write_text(json.dumps({"aliases": {"fast": "claude:alias"}, "reviewers": {"claude": {"model": "base"}}}))
        names = ["fast", "claude", "main", "team", "other"]
        resolved = self.probe(",".join(names), offline=True)["reviewers"]
        jobs = []
        for name in names:
            selection = {key: resolved[name][key] for key in ("cli", "model", "model_source")}
            jobs.append({**self.entries[1], **selection, "id": name})
        jobs.append({**self.entries[1], "cli": "claude", "model": "base", "id": "override"})
        jobs.append({**jobs[0], "id": "observed"})
        self.jobs.write_text(json.dumps(jobs))

        def review(req, *args, **kwargs):
            model = "actual" if req.job_id == "observed" else ""
            return {
                "status": "success",
                "model": model,
                "report": "### Lens: security\nInspected scope: file\nNo findings",
            }

        with (
            patch("pathlib.Path.home", return_value=self.root),
            patch("registry.resolve_binary", return_value="fake"),
            patch("models.catalog", return_value=None),
            patch.dict("adapters.DISPATCH", {"claude": review, "opencode": review}),
        ):
            results = self.call(0, *self.run_args[:-1], str(config))["results"]
        self.assertEqual(
            [(r["model"], r["model_source"]) for r in results],
            [
                ("alias", "user config"),
                ("base", "user config"),
                ("route/main/one", "opencode.model"),
                ("route/team/flash", "opencode.small_model"),
                ("route/other/one", "discovery"),
                ("base", "explicit"),
                ("actual", "parsed"),
            ],
        )

    def test_reject_invalid_model_sources_before_dispatch(self):
        for model, source in (
            ("beta", "parsed"),
            ("route/beta", "discovery"),
            (" ", "user config"),
            ("beta", 7),
            ("beta", "previous run"),
        ):
            with self.subTest(source=source), patch("dispatch.execute") as execute:
                self.jobs.write_text(json.dumps([{**self.entries[0], "model": model, "model_source": source}]))
                self.call(1, *self.run_args)
                execute.assert_not_called()

    def test_follow_up_keeps_inherited_model_source_on_launch_failure(self):
        digest = json.loads((self.work / "baseline.json").read_text())["digest"]
        job = {**self.entries[0], "previous_digest": digest, "model_source": "previous run"}
        self.jobs.write_text(json.dumps([job]))
        with patch("registry.resolve_binary", return_value=None), patch("registry.probe_local_cli", return_value={}):
            result = self.call(0, *self.run_args)["results"][0]
        self.assertEqual(
            (result["status"], result["model"], result["model_source"]), ("failed", "beta", "previous run")
        )

    def test_inventory_and_config_errors_remain_visible(self):
        (self.root / "probe.json").write_text("{invalid")
        with (
            patch("audit_runner.ALL_CLIS", ("opencode",)),
            patch("pathlib.Path.home", return_value=self.root),
            patch("registry.resolve_binary", return_value="fake"),
            patch("process_exec.run_bounded_probe", return_value=(0, "router/one\nrouter/two", "", False)),
        ):
            data = self.call(0, "probe", "--config", str(self.root / "probe.json"))
        self.assertFalse(data["user_config"]["loaded"])
        self.assertIn("invalid user config", data["user_config"]["error"])
        self.assertEqual(data["clis"]["opencode"]["available_models"], ["router/one", "router/two"])

    def test_preferred_model_must_match_discovery(self):
        self.configure(model="route/team/main", small_model="route/team/flash")
        with patch("process_exec.run_bounded_probe", return_value=(0, "route/team/flash\nroute/team/main", "", False)):
            self.assertEqual(self.probe("team")["reviewers"]["team"]["model"], "route/team/main")
        with patch("process_exec.run_bounded_probe", return_value=(0, "route/team/alpha\nroute/team/beta", "", False)):
            self.assertEqual(self.probe("team")["reviewers"]["team"]["status"], "ambiguous")

    def test_status_distinguishes_preflight_failure_from_started_cli(self):
        with patch("registry.resolve_binary", return_value=None), patch("registry.probe_local_cli", return_value={}):
            self.call(0, *self.run_args)
        snapshot = self.call(0, "status", "--work-dir", str(self.work))
        self.assertEqual(snapshot["state"], "finished")
        self.assertTrue(all(not r["started"] and r["status"] == "failed" for r in snapshot["batches"]))
        self.assertNotIn(str(self.work), json.dumps(snapshot))

    def test_background_quota_failure_surfaces_while_peer_is_running(self):
        (self.root / "block").touch()
        self.entries = self.entries[:2]
        self.entries[0]["effort"] = "medium"
        self.entries[1].update(cli="mcode", model="provider/model")
        self.jobs.write_text(json.dumps(self.entries))
        mcode = self.root / "mcode"
        mcode.write_text("""#!/usr/bin/env python3
import json, sys
if "--version" in sys.argv:
    print("fake")
    sys.exit(0)
print(json.dumps({"error":{"message":"Token Plan quota exhausted (2056)"}, "output":"private review"}))
sys.exit(1)
""")
        mcode.chmod(0o700)
        env = dict(os.environ, HOME=str(self.root), PATH=str(self.root) + os.pathsep + os.environ["PATH"])
        cmd = [sys.executable, "-B", str(SCRIPTS / "audit_runner.py"), *self.run_args]
        args = ["status", "--work-dir", str(self.work)]
        with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            try:
                status = self.call(0, *args, "--wait", "5")
                for _ in range(3):
                    slow, fast = status["batches"]
                    if fast["status"] == "failed" and slow["started"]:
                        break
                    status = self.call(0, *args, "--wait", "2", "--since", status["revision"])
                self.assertIsNone(proc.poll())
                self.assertEqual((slow["model"], slow["effort"], slow["lenses"]), ("beta", "medium", ["security"]))
                self.assertEqual(slow["status"], "running")
                self.assertTrue(fast["started"])
                self.assertIn("2056", fast["error"])
                self.assertNotIn("private review", json.dumps(status))
                self.call(0, "cancel", "--work-dir", str(self.work), "--only", "slow")
                proc.communicate(timeout=5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def test_status_never_treats_abandoned_snapshot_as_live(self):
        import progress

        progress.Progress(self.work, audit_runner._load_jobs(self.jobs, self.repo, self.work), lambda line: None)
        args = ["status", "--work-dir", str(self.work)]
        self.assertEqual(self.call(0, *args)["state"], "interrupted")
        self.call(1, *args, "--wait", "61")
        snapshot = self.work / progress.FILENAME
        snapshot.write_text('{"batches": [{}]}')
        self.call(1, *args)
        snapshot.unlink()
        snapshot.symlink_to(self.jobs)
        self.call(1, *args)
