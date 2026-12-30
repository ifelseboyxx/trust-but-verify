"""TDD tests for generic OpenCode --verbose passthrough, external_directory isolation, salvage, and --paths."""

from __future__ import annotations

import io
import json
import stat
import subprocess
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
import isolation  # noqa: F401
import models
import workspace


def _write_exec(path: Path, body: str) -> Path:
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _init_repo(repo: Path) -> None:
    for cmd in (
        ["git", "-C", str(repo), "init", "-b", "main"],
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"],
        ["git", "-C", str(repo), "config", "user.name", "T"],
    ):
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (repo / "src").mkdir()
    (repo / "src" / "keep.py").write_text("a = 1\n", encoding="utf-8")
    (repo / "other.py").write_text("b = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, stdout=subprocess.DEVNULL)


class OpenCodeAndPathsTests(unittest.TestCase):
    def test_parse_opencode_models_verbose_and_generic_plugin_passthrough(self) -> None:
        verbose_stdout = (
            "router/vendor/model-alpha\n"
            + json.dumps(
                {
                    "id": "vendor/model-alpha",
                    "name": "Model Alpha",
                    "limit": {"context": 200000, "output": 32000},
                    "variants": {"high": {"reasoningEffort": "high"}, "xhigh": {"reasoningEffort": "xhigh"}},
                },
                indent=2,
            )
            + "\nrouter/vendor/model-beta\n"
            + json.dumps(
                {
                    "id": "vendor/model-beta",
                    "name": "Model Beta",
                    "variants": {"low": {}, "medium": {}, "high": {}, "max": {}},
                },
                indent=2,
            )
            + "\n"
        )
        parsed = models.parse_opencode_models_verbose(verbose_stdout)
        self.assertEqual(sorted(parsed.keys()), ["router/vendor/model-alpha", "router/vendor/model-beta"])

        patch, variants = models.resolve_opencode_model_meta(
            "router/vendor/model-alpha",
            local_cfg={"provider": {"router": {"npm": "@ai-sdk/openai-compatible"}}},
            catalog=models.Catalog(entries=parsed),
            anomalies=[],
        )
        entry = patch["provider"]["router"]["models"]["vendor/model-alpha"]
        self.assertEqual(entry["name"], "Model Alpha")
        self.assertEqual(entry["limit"], {"context": 200000, "output": 32000})
        self.assertEqual(variants, ["high", "xhigh"])

        # Static model in opencode.json needs no patch but still surfaces its variants.
        static_patch, static_variants = models.resolve_opencode_model_meta(
            "static/m1",
            local_cfg={"provider": {"static": {"models": {"m1": {"variants": {"low": {}, "high": {}}}}}}},
            catalog=models.Catalog(),
            anomalies=[],
        )
        self.assertEqual(static_patch, {})
        self.assertEqual(static_variants, ["low", "high"])

    def test_opencode_narrow_external_dir_variant_clamp_and_salvage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_repo(repo)
            work = root / "trust-but-verify-oc"
            work.mkdir()
            (work / "other-job.md").write_text("SECRET OTHER JOB\n", encoding="utf-8")
            diff_file = work / "diff.patch"
            diff_file.write_text("diff --git a/src/keep.py b/src/keep.py\n" + ("+x\n" * 50), encoding="utf-8")
            brief = work / "brief.md"
            brief.write_text(f"Inspect {work}/diff.patch\n", encoding="utf-8")

            fake_bin = root / "bin"
            fake_bin.mkdir()
            calls_log = root / "oc_calls.jsonl"
            verbose_payload = (
                "router/vendor/model-alpha\n"
                + json.dumps(
                    {
                        "id": "vendor/model-alpha",
                        "name": "Model Alpha",
                        "variants": {"high": {"reasoningEffort": "high"}, "xhigh": {"reasoningEffort": "xhigh"}},
                    }
                )
                + "\n"
            )
            _write_exec(
                fake_bin / "opencode",
                f"""
import json, os, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("1.19.6")
    sys.exit(0)
if args[:1] == ["models"] and "--verbose" in args:
    sys.stdout.write({verbose_payload!r})
    sys.exit(0)
with open({str(calls_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "cfg": os.environ.get("OPENCODE_CONFIG_CONTENT", "")}}) + "\\n")
if "-s" in args:
    print(json.dumps({{
        "type": "text", "sessionID": "ses_perm1",
        "part": {{"text": "### Lens: code-review\\nInspected scope: src.py\\nNo findings"}},
    }}), flush=True)
    print(json.dumps({{
        "type": "step_finish", "sessionID": "ses_perm1",
        "part": {{"tokens": {{"input": 20, "output": 10}}}},
    }}), flush=True)
    sys.exit(0)
print(json.dumps({{
    "type": "tool_use", "sessionID": "ses_perm1",
    "part": {{"tool": "read", "state": {{"status": "error", "error": "The user rejected permission"}}}},
}}), flush=True)
print(json.dumps({{
    "type": "step_finish", "sessionID": "ses_perm1",
    "part": {{"reason": "tool-calls", "tokens": {{"input": 100, "output": 5}}}},
}}), flush=True)
sys.exit(0)
""",
            )
            with (
                mock.patch("registry.resolve_binary", return_value=str(fake_bin / "opencode")),
                mock.patch(
                    "opencode_adapter.read_opencode_config",
                    return_value={"model": "router/vendor/model-alpha", "mcp": {"bad": {}}},
                ),
            ):
                res = adapters.run_adapter(
                    adapters.AdapterRequest(
                        job_id="oc-1",
                        cli="opencode",
                        repo_root=repo,
                        work_dir=work,
                        brief_path=brief,
                        diff_path=diff_file,
                        depth="light",
                        lenses=["code-review"],
                    ),
                    cfg={},
                )

            self.assertEqual(res["status"], "success")
            self.assertEqual(res["effort"], "high")
            self.assertIn("effort clamped (low->high)", res["notes"])
            self.assertEqual(res["usage"]["input_tokens"], 120)
            self.assertTrue(any("salvage" in a for a in res["anomalies"]))

            logged = [json.loads(line) for line in calls_log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(logged), 2)
            r1_cfg = json.loads(logged[0]["cfg"])
            self.assertEqual(r1_cfg["mcp"]["bad"]["enabled"], False)
            self.assertEqual(r1_cfg["permission"]["write"], "deny")
            self.assertEqual(r1_cfg["provider"]["router"]["models"]["vendor/model-alpha"]["name"], "Model Alpha")
            ext_perm = r1_cfg["permission"]["external_directory"]
            r1_args = logged[0]["args"]
            expected_dir = Path(r1_args[r1_args.index("-f") + 1]).resolve().parent
            self.assertEqual(expected_dir.parent, work.resolve())
            self.assertEqual({f.name for f in expected_dir.iterdir()}, {"brief.md", "diff.patch"})
            self.assertEqual(ext_perm.get("*"), "deny")
            self.assertEqual(ext_perm.get(f"{expected_dir}/*"), "allow")
            self.assertNotIn(f"{work.resolve()}/*", ext_perm)

            self.assertIn("--variant", r1_args)
            self.assertEqual(r1_args[r1_args.index("--variant") + 1], "high")
            # Round 1 did not pass -m because model came from opencode.json local config.
            self.assertNotIn("-m", r1_args)
            f_idx = r1_args.index("-f")
            self.assertIn("attached diff.patch", Path(r1_args[f_idx + 1]).read_text(encoding="utf-8"))

    def test_prepare_paths_filter_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            _init_repo(repo)
            (repo / "src" / "keep.py").write_text("a = 2\n", encoding="utf-8")
            (repo / "src" / "new_keep.py").write_text("c = 3\n", encoding="utf-8")
            (repo / "other.py").write_text("b = 2\n", encoding="utf-8")

            out_patch = root / "scoped.patch"
            meta = workspace.generate_diff_patch(repo, out_patch, diff_spec="HEAD", paths=["src"])
            self.assertFalse(meta["empty"])
            text = out_patch.read_text(encoding="utf-8")
            self.assertIn("src/keep.py", text)
            self.assertIn("src/new_keep.py", text)
            self.assertNotIn("other.py", text)

            for bad in ("", " ", "--stat", "../escape", "/etc/passwd", ":(exclude)src", "."):
                with self.assertRaises(ValueError):
                    workspace.generate_diff_patch(repo, root / "bad.patch", diff_spec="HEAD", paths=[bad])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = audit_runner.main(["prepare", "--repo", str(repo), "--diff", "HEAD", "--paths", "src/keep.py"])
            self.assertEqual(rc, 0)
            work = Path(json.loads(buf.getvalue())["work_dir"])
            try:
                self.assertIn("src/keep.py", (work / "diff.patch").read_text(encoding="utf-8"))
                self.assertTrue(work.name.startswith("trust-but-verify-"))
            finally:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(audit_runner.main(["cleanup", "--work-dir", str(work)]), 0)


if __name__ == "__main__":
    unittest.main()
