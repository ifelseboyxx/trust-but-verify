from __future__ import annotations

import json
import os
import re
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "trust-but-verify" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import adapters
import exec_adapter
import grok_adapter
import process_exec as pexec


class ProcessAndAdapterHardeningTests(unittest.TestCase):
    def test_exec_keeps_quoted_skill_names_literal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root / "brief.md"
            original = "Review the example `$sample-check ...` and the literal &#36;."
            brief.write_text(original, encoding="utf-8")
            patch = root / "diff.patch"
            patch.write_text("+$patch-check\n", encoding="utf-8")
            for cli in ("traecli", "codex"):
                for followup in ("", "/sample-check F01", "Explain `$sample-check`"):
                    req = adapters.AdapterRequest(
                        "example",
                        cli,
                        root,
                        root,
                        brief_path=None if followup else brief,
                        diff_path=None if followup else patch,
                        lenses=["ripple"],
                        resume_session="saved" if followup else "",
                        followup_text=followup,
                    )
                    with (
                        self.subTest(cli=cli, followup=followup),
                        mock.patch.object(pexec, "probe_exec_sandbox", return_value=("blocked", True)),
                        mock.patch.object(pexec, "run_capture", return_value=(0, "", "", False)) as capture,
                    ):
                        exec_adapter.run_exec(cli, req, cli, 10, resolved_model="", resolved_effort="")
                        sent = capture.call_args.kwargs["stdin_text"]
                        self.assertNotIn("$sample-check", sent)
                        self.assertNotIn("$patch-check", sent)
                        self.assertFalse(sent.lstrip().startswith("/"))
                        header, _, body = sent.partition("\n\n")
                        for marker in re.findall(r"&#0*36;", header):
                            body = body.replace(marker, "$")
                        self.assertTrue(body.startswith(followup or original))
                        if not followup:
                            self.assertIn("+$patch-check", body)
            self.assertEqual(brief.read_text(encoding="utf-8"), original)

    def test_run_stream_jsonl_rejects_symlink_before_spawning_child(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "spawned.txt"
            target = root / "real.jsonl"
            target.write_text("keep", encoding="utf-8")
            link = root / "out.jsonl"
            link.symlink_to(target)
            cmd = [sys.executable, "-c", f"from pathlib import Path; Path({str(marker)!r}).write_text('ran')"]
            with self.assertRaises(ValueError):
                pexec.run_stream_jsonl(
                    cmd,
                    cwd=root,
                    env=pexec.build_child_env(),
                    out_jsonl=link,
                    timeout_sec=5.0,
                    transform=lambda line: line,
                    root_dir=root,
                )
            self.assertFalse(marker.exists())
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_grandchild_holding_pipe_does_not_cause_false_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pid_file = root / "grandchild.pid"
            script = (
                "import signal, subprocess, sys, time; "
                "gc = subprocess.Popen([sys.executable, '-c', "
                "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)']); "
                f"open({str(pid_file)!r}, 'w').write(str(gc.pid)); "
                "print('done', flush=True)"
            )
            started = time.monotonic()
            rc, stdout, _stderr, timed_out = pexec.run_capture(
                [sys.executable, "-c", script],
                cwd=root,
                env=pexec.build_child_env(),
                stdin_text=None,
                timeout_sec=15.0,
                grace_sec=0.4,
            )
            elapsed = time.monotonic() - started
            self.assertEqual(rc, 0)
            self.assertFalse(timed_out)
            self.assertEqual(stdout.strip(), "done")
            self.assertLess(elapsed, 5.0)
            gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
            for _ in range(20):
                try:
                    os.kill(gc_pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            with self.assertRaises(ProcessLookupError):
                os.kill(gc_pid, 0)

    def test_timeout_calls_terminate_proc_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_terminate = pexec.terminate_proc
            with mock.patch.object(pexec, "terminate_proc", side_effect=real_terminate) as spy:
                rc, _out, _err, timed_out = pexec.run_capture(
                    [sys.executable, "-c", "import time; time.sleep(30)"],
                    cwd=root,
                    env=pexec.build_child_env(),
                    stdin_text=None,
                    timeout_sec=0.2,
                    timeout_sig=signal.SIGTERM,
                    grace_sec=0.5,
                )
            self.assertTrue(timed_out)
            self.assertEqual(rc, 124)
            self.assertEqual(spy.call_count, 1)

    def test_get_cli_version_rejects_nonzero_and_probe_codex_resolves_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad = root / "bad-cli"
            bad.write_text("#!/bin/sh\necho 'Bearer secret-token-123456' >&2\nexit 2\n", encoding="utf-8")
            bad.chmod(0o755)
            self.assertEqual(pexec.get_cli_version(str(bad)), "")

            fake_codex = root / "fake-codex"
            fake_codex.write_text(
                '#!/bin/sh\n[ "$1" = "sandbox" ] && [ "$2" = "--" ] && [ -x "$3" ] && exec "$3"\nexit 1\n',
                encoding="utf-8",
            )
            fake_codex.chmod(0o755)
            self.assertEqual(pexec.probe_exec_sandbox("codex", str(fake_codex)), ("read-only", False))

    def test_codex_failure_surfaces_redacted_stderr_anomaly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root / "brief.md"
            brief.write_text("# Brief\n", encoding="utf-8")
            req = adapters.AdapterRequest("cx", "codex", root, root, brief_path=brief, lenses=["security"])
            with (
                mock.patch("registry.resolve_binary", return_value="mock-codex"),
                mock.patch("process_exec.probe_exec_sandbox", return_value=("read-only", False)),
                mock.patch(
                    "process_exec.run_capture",
                    return_value=(1, "", "OpenAI Codex v0.1.0\nError: invalid api_key=sk-secret1234567890", False),
                ),
            ):
                res = adapters.run_adapter(req, {}, local_defaults=("", "", None))
            self.assertEqual(res["status"], "failed")
            self.assertTrue(any("invalid" in a for a in res["anomalies"]))
            self.assertFalse(any("sk-secret1234567890" in a for a in res["anomalies"]))

    def test_grok_accepts_null_stop_reason_and_subtype_and_handles_deep_json(self) -> None:
        payload = json.dumps({"subtype": None, "stopReason": None, "result": "### Lens: security\nNo findings"})
        parsed = grok_adapter.parse_grok_output(0, False, payload)
        self.assertEqual(parsed["status"], "success")
        self.assertEqual(parsed["stop_reason"], "")

        deep = "[" * 1500 + "]" * 1500
        bad = grok_adapter.parse_grok_output(0, False, deep)
        self.assertEqual(bad["status"], "failed")
        self.assertEqual(bad["output_issue"], "invalid_json")

    def test_fallback_toml_matches_tomllib_on_comments_hashes_and_dotted_keys(self) -> None:
        import registry

        sample = (
            'model = "gpt#5" # inline comment\n'
            'models.default = "grok-3"\n'
            "literal = 'a\"#b' # literal comment\n"
            "[thinking] # section comment\n"
            'effort = "high" # trailing\n'
        )
        parsed = registry._fallback_toml_kv(sample)
        self.assertEqual(parsed["model"], "gpt#5")
        self.assertEqual(parsed["models"]["default"], "grok-3")
        self.assertEqual(parsed["literal"], 'a"#b')
        self.assertEqual(parsed["thinking"]["effort"], "high")
        if registry.tomllib is not None:
            self.assertEqual(parsed, registry.tomllib.loads(sample))
        escaped = registry._fallback_toml_kv('escaped = "foo\\"#bar" # trailing\n')
        self.assertEqual(escaped["escaped"], 'foo\\"#bar')


if __name__ == "__main__":
    unittest.main()
