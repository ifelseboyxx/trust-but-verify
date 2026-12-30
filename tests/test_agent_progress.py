"""Live progress: what a CLI prints becomes status fields, a shared progress file and the watch view."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[1] / "skills/trust-but-verify/scripts"
sys.path.insert(0, str(SCRIPTS))
import activity
import agent_progress
import audit_runner
import cli_adapters_extra
import isolation  # noqa: F401
import process_exec as pexec
import progress
import progress_view
import stream_filters

AGY_TOOL = {
    "event": "step_update",
    "step_update": {
        "step_index": 3,
        "step_type": "tool",
        "tool_name": "read_file",
        "tool_info": {"parameters": {"Path": "/repo/calc.py"}},
    },
}
MCODE_CALL = {
    "schemaVersion": 1,
    "sequence": 8,
    "type": "item.updated",
    "item": {"id": "c1", "type": "tool_call", "toolCall": {"name": "read", "input": {"path": "/repo/calc.py"}}},
}
REPORT = "### Lens: security\nInspected scope: calc.py:1\nNo findings"


def read(cli: str, *lines, stream: str = "stdout"):
    seen = []
    reader = activity.Reader(cli, seen.append)
    for line in lines:
        reader.feed(stream, ((line if isinstance(line, str) else json.dumps(line)) + "\n").encode())
    return [a for a in seen if a]


class ActivityTests(unittest.TestCase):
    def test_each_cli_stream_names_the_tool_and_target(self):
        claude = {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Grep", "input": {"pattern": "add"}}]},
        }
        kimi = {
            "role": "assistant",
            "tool_calls": [{"id": "k1", "function": {"name": "Read", "arguments": '{"path": "/repo/calc.py"}'}}],
        }
        opencode = {
            "type": "tool_use",
            "part": {"tool": "read", "callID": "o1", "state": {"input": {"filePath": "/a/b.py"}}},
        }
        for cli, line, kind, target in (
            ("claude", claude, "search", "add"),
            ("codebuddy", claude, "search", "add"),
            ("kimi", kimi, "read", "calc.py"),
            ("opencode", opencode, "read", "b.py"),
            ("agy", AGY_TOOL, "read", "calc.py"),
            ("mcode", MCODE_CALL, "read", "calc.py"),
        ):
            with self.subTest(cli=cli):
                found = read(cli, line)[-1]
                self.assertEqual((found.kind, found.target, len(found.calls)), (kind, target, 1))

    def test_exec_clis_report_commands_from_stderr(self):
        for cli in ("codex", "traecli"):
            lines = ("exec", "/bin/zsh -lc 'git diff --stat' in /repo", " succeeded in 0ms:", "codex")
            found = read(cli, *lines, stream="stderr")
            self.assertEqual([(a.kind, a.target) for a in found], [("run", "git diff --stat"), ("reply", "")])

    def test_trae_built_in_tools_and_batch_searches_are_named(self):
        found = read("traecli", "exec", "Read in /", stream="stderr")[-1]
        self.assertEqual((found.kind, found.target), ("read", ""))
        params = {"cwd": "/repo", "queries": [{"pattern": "allowed", "type": "text"}, {"pattern": "*.py"}]}
        step = {
            "step_index": 3,
            "step_type": "tool",
            "tool_name": "mcp_batch_search",
            "tool_info": {"parameters": params},
        }
        found = read("agy", {"event": "step_update", "step_update": step})[-1]
        self.assertEqual((found.kind, found.target), ("search", "allowed"))

    def test_unknown_or_broken_lines_only_count_as_output(self):
        seen = []
        reader = activity.Reader("agy", seen.append)
        for raw in (b"not json\n", b"[]\n", b'{"event":"step_update","step_update":7}\n', b"\xff\xfe\n"):
            reader.feed("stdout", raw)
        self.assertEqual(seen, [None] * 4)

    def test_targets_are_redacted_and_safe_for_terminals(self):
        command = "curl -u bob:hunter22 --token abcdef123 https://bob:pw12345@host \x1b[31m\u202eX"
        line = {"item": {"id": "c", "type": "tool_call", "toolCall": {"name": "bash", "input": {"command": command}}}}
        target = read("mcode", line)[-1].target
        for secret in ("hunter22", "abcdef123", "pw12345", "\x1b", "\u202e"):
            self.assertNotIn(secret, target)
        self.assertLessEqual(len(target), activity.MAX_TARGET_CHARS)


class StreamedResultTests(unittest.TestCase):
    """agy and mcode stream so that progress is visible. Their final JSON must reach the parsers unchanged."""

    def capture(self, body: str, keep, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            return pexec.run_capture(
                [sys.executable, "-c", body],
                cwd=Path(tmp),
                env=pexec.build_child_env(),
                stdin_text=None,
                timeout_sec=10,
                keep_line=keep,
                **kwargs,
            )

    def test_final_result_is_unwrapped_and_steps_are_dropped(self):
        agy, mcode = (
            {"status": "SUCCESS", "response": "ok"},
            {"type": "exec.result", "status": "succeeded", "output": "ok"},
        )
        for keep, step, last, expected in (
            (stream_filters.keep_agy_result, AGY_TOOL, {"event": "result", "result": agy}, agy),
            (
                stream_filters.keep_mcode_result,
                MCODE_CALL,
                {"sequence": 9, "type": "exec.completed", "result": mcode},
                mcode,
            ),
        ):
            body = f"print({json.dumps(step)!r}); print({json.dumps(last)!r}, end='')"
            self.assertEqual(json.loads(self.capture(body, keep)[1]), expected)
            # Older CLI versions and startup errors print one plain object.
            self.assertEqual(json.loads(self.capture(f"print({json.dumps(expected)!r})", keep)[1]), expected)

    def test_an_event_cut_off_by_a_kill_never_reaches_the_report(self):
        for keep, cut in (
            (stream_filters.keep_agy_result, '{"event":"step_update","step_update":{"text_delta":"half a sen'),
            (stream_filters.keep_mcode_result, '{"schemaVersion":1,"sequence":4,"item":{"text":"half a sen'),
        ):
            self.assertEqual(self.capture(f"print({cut!r}, end='')", keep)[1], "")

    def test_a_long_stream_keeps_its_result(self):
        step = json.dumps({**MCODE_CALL, "pad": "x" * 1000})
        last = json.dumps({"sequence": 9, "result": {"type": "exec.result", "status": "succeeded"}})
        cut: list[bool] = []
        body = f"print(({step!r} + chr(10)) * 50 + {last!r})"
        out = self.capture(body, stream_filters.keep_mcode_result, max_stdout_bytes=2000, truncated_out=cut)[1]
        self.assertEqual((json.loads(out)["status"], cut), ("succeeded", []))

    def test_adapters_ask_for_streams(self):
        for run in (cli_adapters_extra.run_agy, cli_adapters_extra.run_mcode):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "brief.md").write_text("brief")
                req = mock.Mock(
                    job_id="j", repo_root=root, work_dir=root, brief_path=root / "brief.md", resume_session=""
                )
                req.prompt_with_attachments.return_value = ("p", [])
                with (
                    mock.patch.object(pexec, "run_capture", return_value=(0, "{}", "", False)) as capture,
                    mock.patch.object(pexec, "get_cli_version", return_value=""),
                ):
                    run(req, "cli", 10, resolved_model="", resolved_effort="")
            cmd = capture.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
            self.assertTrue(callable(capture.call_args.kwargs["keep_line"]))


class ReviewProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo, self.work, self.shared = (self.root / n for n in ("repo", "work", "shared"))
        self.repo.mkdir()
        (self.repo / "file").write_text("src")
        self.use_folder(self.shared)
        self.args = ["--repo", str(self.repo), "--work-dir", str(self.work)]
        self.call(0, "prepare", *self.args)
        (self.work / "b.md").write_text("brief")
        entry = {"cli": "agy", "id": "one", "lenses": ["security"], "brief_path": str(self.work / "b.md")}
        self.jobs = self.work / "jobs.json"
        self.jobs.write_text(json.dumps([{**entry, "title": "Check auth"}]))
        self.binary = self.root / "agy"
        self.write_cli(REPORT)

    def use_folder(self, folder: Path):
        patcher = mock.patch.dict(os.environ, {"AGENT_PROGRESS_DIR": str(folder)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_cli(self, response: str, wait: float = 0):
        last = {"event": "result", "result": {"status": "SUCCESS", "response": response}}
        self.binary.write_text(
            f"#!{sys.executable}\nimport sys, time\n"
            "if '--version' in sys.argv: print('fake'); sys.exit(0)\n"
            f"print({json.dumps(AGY_TOOL)!r}, flush=True); time.sleep({wait}); print({json.dumps(last)!r})\n"
        )
        self.binary.chmod(0o700)

    def call(self, expected, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(audit_runner.main(list(args)), expected)
        self.stderr = err.getvalue()
        return out.getvalue()

    def review(self, *extra):
        with (
            mock.patch("registry.resolve_binary", return_value=str(self.binary)),
            mock.patch("registry.probe_local_cli", return_value={}),
        ):
            args = ["run", *self.args, "--jobs", str(self.jobs), "--config", str(self.root / "none"), "--keep-workdir"]
            return json.loads(self.call(0, *args, *extra))

    def boards(self):
        return [json.loads(p.read_text()) for p in sorted(self.shared.glob("*.json"))]

    def test_a_review_writes_one_shared_progress_file(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            self.assertEqual(self.review()["results"][0]["status"], "success")
        (board,) = self.boards()
        (job,) = board["jobs"]
        self.assertEqual((board["version"], board["source"], board["caller"]), (1, "trust-but-verify", "claude"))
        self.assertEqual((board["pid"], board["cwd"]), (os.getpid(), os.getcwd()))
        self.assertGreaterEqual(board["closed_at"], job["ended_at"])
        self.assertEqual((job["agent"], job["name"], job["title"]), ("agy", "Gemini", "Check auth"))
        self.assertEqual((job["state"], job["steps"], job["reason"]), ("success", 1, ""))
        self.assertEqual(job["action"], {"kind": "read", "target": "calc.py"})
        self.assertNotIn("Inspected scope", json.dumps(board))
        self.assertEqual([p.stat().st_mode & 0o777 for p in (self.shared, *self.shared.iterdir())], [0o700, 0o600])

    def test_the_file_names_the_host_and_its_session(self):
        for own, expected in (
            ({}, ("", "")),
            ({"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "c1"}, ("claude", "c1")),
            ({"CODEX_THREAD_ID": "t1", "CODEX_CI": "1"}, ("codex", "t1")),
            ({"ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CONVERSATION_ID": "a1"}, ("agy", "a1")),
            ({"CODEBUDDY_SESSION_ID": "b1"}, ("codebuddy", "")),
            ({"TRAECLI_THREAD_ID": "r1", "CODEX_SANDBOX": "seatbelt"}, ("traecli", "r1")),
            ({"GROK_AGENT": "1"}, ("grok", "")),
            ({"KIMI_CODE_SESSION_ID": "k1"}, ("kimi", "k1")),
            ({"OPENCODE_PID": "7"}, ("opencode", "")),
        ):
            with self.subTest(own=own), mock.patch.dict(os.environ, own):
                self.review()
                board = self.boards()[-1]
                self.assertEqual((board["caller"], board["session_id"]), expected)

    def test_a_host_inside_another_host_is_left_unnamed(self):
        claude = {"CLAUDE_CODE_SESSION_ID": "c1"}
        for other in ({"CODEX_THREAD_ID": "t1"}, {"ANTIGRAVITY_CONVERSATION_ID": "a1"}, {"OPENCODE_PID": "7"}):
            with self.subTest(other=other), mock.patch.dict(os.environ, {**claude, **other}):
                self.review()
                board = self.boards()[-1]
                self.assertEqual((board["caller"], board["session_id"]), ("", ""))

    def test_reviewers_do_not_inherit_the_host_session(self):
        host = {var: "x" for var in (*pexec.HOST_SESSION_ENV_VARS, "CLAUDE_CODE_SESSION_ID", "CODEBUDDY_SESSION_ID")}
        with mock.patch.dict(os.environ, host):
            self.assertFalse(host.keys() & pexec.build_child_env(target_cli="codex").keys())

    def test_incomplete_report_and_rerun_are_named(self):
        self.write_cli("no sections here")
        self.review()
        self.review("--only", "one")
        first, second = (board["jobs"][0] for board in self.boards())
        self.assertEqual(first["state"], "failed")
        self.assertIn("security", first["reason"])
        self.assertEqual((first["title"], second["title"]), ("Check auth", "Check auth (rerun 1)"))

    def test_status_shows_what_the_reviewer_is_doing(self):
        import threading

        self.write_cli(REPORT, wait=3)
        thread = threading.Thread(target=self.review)
        thread.start()
        row: dict = {}
        for _ in range(40):
            with contextlib.suppress(ValueError, OSError):
                row = progress.status(self.work, 0, "")["batches"][0]
            if row.get("activity"):
                break
            time.sleep(0.1)
        thread.join()
        self.assertEqual((row["activity"], row["tool_calls"]), ({"kind": "read", "target": "calc.py"}, 1))
        self.assertIn(row["idle_sec"], range(4))
        self.assertNotIn("last_output", row)
        self.assertNotIn("idle_sec", progress.status(self.work, 0, "")["batches"][0])

    def test_reviewed_repository_is_never_written(self):
        inside = self.repo / "state"
        self.use_folder(inside)
        self.assertTrue(self.review()["baseline"]["clean"])
        self.assertFalse(inside.exists())

    def test_a_broken_folder_does_not_affect_the_review(self):
        self.shared.write_text("a file, not a folder")
        self.assertEqual(self.review()["results"][0]["status"], "success")
        self.assertIn("shared progress stopped", self.stderr)

    def test_old_files_of_this_format_are_pruned_and_others_kept(self):
        self.shared.mkdir(mode=0o700)
        old, fresh, other = (self.shared / n for n in ("1700000000000-1.json", "1700000000001-1.json", "notes.json"))
        for path in (old, fresh, other):
            path.write_text("{}")
        for path in (old, other):
            os.utime(path, (1, 1))
        self.review()
        self.assertEqual((old.exists(), fresh.exists(), other.exists()), (False, True, True))

    def test_interrupted_runner_closes_open_batches(self):
        requests = audit_runner._load_jobs(self.jobs, self.repo, self.work)
        board = agent_progress.Board(requests, {"one": "agy"}, {}, lambda line: None)
        board.update("one", "running")
        board.close()
        self.assertEqual(self.boards()[0]["jobs"][0]["state"], "cancelled")


class WatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        patcher = mock.patch.dict(os.environ, {"AGENT_PROGRESS_DIR": str(self.folder)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = time.time()

    def put(self, name="1700000000000-1.json", job=None, **board):
        base = {
            "id": "one", "agent": "agy", "name": "Gemini", "title": "Check auth", "state": "running",
            "started_at": self.now - 65, "last_at": self.now - 7, "ended_at": None,
            "action": {"kind": "read", "target": "calc.py"}, "steps": 3, "reason": "",
        }  # fmt: skip
        data = {
            "version": 1, "source": "x", "pid": os.getpid(), "caller": "claude", "cwd": os.getcwd(),
            "started_at": self.now - 65, "closed_at": None, "jobs": [{**base, **(job or {})}],
        }  # fmt: skip
        (self.folder / name).write_text(json.dumps({**data, **board}))
        return progress_view.render(progress_view.load(self.now), self.now)

    def test_rows_cover_each_state(self):
        ended = {"ended_at": self.now - 5}
        for job, parts in (
            ({}, ("Gemini", "Check auth", "01:05", "read calc.py", "3 steps", "7s ago", "from Claude")),
            ({"last_at": self.now - 100}, ("quiet 1m40s",)),
            ({"last_at": self.now - 400}, ("no activity 6m40s",)),
            ({"state": "queued"}, ("queued",)),
            ({**ended, "state": "success"}, ("●", "done", "01:00")),
            ({**ended, "state": "failed", "reason": "quota exhausted"}, ("×", "failed: quota exhausted")),
        ):
            text = self.put(job=job)
            for part in parts:
                self.assertIn(part, text)
        self.assertIn("interrupted", self.put(pid=2**22 + 12345))

    def test_other_projects_and_invalid_files_are_skipped(self):
        for bad in (
            {"cwd": "/somewhere/else"}, {"version": 2}, {"pid": 0}, {"jobs": []}, {"closed_at": self.now - 60},
            {"job": {"state": "odd"}}, {"job": {"steps": -1}}, {"job": {"action": {"kind": "odd", "target": ""}}},
            {"job": {"last_at": float("nan")}}, {"job": {"title": 5}},
        ):  # fmt: skip
            with self.subTest(bad=bad):
                self.assertEqual(self.put(**bad), "")

    def test_terminal_sequences_are_removed_and_rows_fit(self):
        text = self.put(job={"title": "\x1b]0;x\x07审核" * 60})
        self.assertNotIn("\x1b", text)
        for line in progress_view.fit(text, 40).splitlines():
            self.assertLessEqual(progress_view.columns(line), 40)

    def test_watch_prints_once_without_a_terminal(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit_runner.main(["watch"]), 0)
        self.assertIn("No reviews running", out.getvalue())


if __name__ == "__main__":
    unittest.main()
