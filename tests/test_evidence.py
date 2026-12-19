"""Regression checks for bounded, numbered reviewer evidence."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "trust-but-verify" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import evidence
import workspace


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()

    def write(self, path: str, text: str) -> Path:
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def test_whole_repo_inventory_is_opt_in_filtered_and_bounded(self):
        self.write("gate.py", "limit=2\n")
        self.write("tests/test_gate.py", "private test content\n")
        self.write(".gitignore", "ignored.py\n")
        self.write("ignored.py", "ignored\n")
        self.write(".hidden.py", "hidden\n")
        self.write("cert.key", "key\n")
        outside = self.write("../outside", "outside\n")
        (self.repo / "link.py").symlink_to(outside)
        os.link(outside, self.repo / "hard.py")

        def bundle():
            return evidence.build_evidence(self.repo, "", targets=["gate.py"], include_inventory=True)

        self.assertIn("Uncovered: file inventory unavailable", bundle())
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.assertNotIn("test_gate.py", evidence.build_evidence(self.repo, "", targets=["gate.py"]))
        out = bundle()
        self.assertIn("tests/test_gate.py", out)
        self.assertIn("gate.py:1 limit=2", out)
        for excluded in ("private test content", "ignored.py", ".hidden.py", "link.py", "hard.py", "cert.key"):
            self.assertNotIn(excluded, out)
        with patch.object(evidence, "MAX_INVENTORY_BYTES", 10):
            limited = bundle()
            self.assertIn("Uncovered: file inventory incomplete", limited)
            self.assertNotIn("test_gate.py", limited)
            self.assertIn("gate.py:1 limit=2", limited)

    def test_hunks_find_enclosing_declaration_and_one_hop_only(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.write(".gitignore", "private.mts\n")
        self.write("private.mts", "checkDrift('ignored')\n")
        self.write("src/project-io.mts", "export function readProjectText() { return 'text' }\n")
        self.write("src/recipe.mts", "export function loadRecipe() { return readRecipe() }\n")
        self.write("src/other.mts", "export function readRecipe() { return 'second hop' }\n")
        self.write("src/index.mts", "export function runCLI() { return checkDrift() }\n")
        self.write("tests/check.test.mts", "test('cli', () => checkDrift())\n")
        self.write(
            "src/check drift.mts",
            "export function checkDrift() {\n" + "\n" * 20 + "  return loadRecipe(readProjectText())\n}\n",
        )
        out = self.repo.parent / "diff.patch"
        workspace.generate_diff_patch(self.repo, out, paths=["src/check drift.mts"])
        bundle = evidence.build_evidence(self.repo, out.read_text(encoding="utf-8"), targets=[])
        self.assertIn("src/check drift.mts:22   return loadRecipe(readProjectText())", bundle)
        self.assertIn("src/check drift.mts:1 export function checkDrift()", bundle)
        self.assertIn("src/project-io.mts:1", bundle)
        self.assertIn("src/recipe.mts:1", bundle)
        self.assertIn("src/index.mts:1", bundle)
        self.assertIn("tests/check.test.mts:1", bundle)
        self.assertNotIn("second hop", bundle)
        self.assertNotIn("ignored", bundle)

    def test_overlapping_windows_are_merged_and_stale_patch_is_marked(self):
        self.write("module.py", "def verify():\n" + "\n" * 30 + "    answer = 1\n    return answer\n")
        diff = "diff --git a/module.py b/module.py\n--- a/module.py\n+++ b/module.py\n"
        diff += "@@ -32 +32 @@\n-    answer = 0\n+    answer = 1\n@@ -33 +33 @@\n+    return answer\n"
        bundle = evidence.build_evidence(self.repo, diff, targets=[])
        self.assertEqual(bundle.count("module.py:32 "), 1)
        self.assertIn("module.py:1 def verify():", bundle)
        self.assertIn("module.py:33     return answer", bundle)
        changed = diff.replace("answer = 1", "answer = 2")
        self.assertIn("Uncovered", evidence.build_evidence(self.repo, changed, targets=[]))

    def test_reject_unsafe_and_unavailable_inputs(self):
        self.write("README.md", "overview\n")
        self.write("../external/leak.py", "outside\n")
        (self.repo / "link.py").symlink_to(self.repo.parent / "external/leak.py")
        (self.repo / "linked").symlink_to(self.repo.parent / "external")
        os.link(self.repo.parent / "external/leak.py", self.repo / "hard.py")
        os.mkfifo(self.repo / "pipe.py")
        for path in ("dist/file.py", ".env", "package-lock.json", ".git/config", "blob.txt", "node_modules/a.js"):
            self.write(path, "secret\x00" if path == "blob.txt" else "secret")
        targets = [
            "README.md",
            "linked/leak.py",
            "hard.py",
            "pipe.py",
            ".env",
            "dist/file.py",
            "package-lock.json",
            ".git/config",
            "blob.txt",
            "node_modules/a.js",
            str(self.repo.parent / "external/leak.py"),
            "missing.py",
        ]
        diff = "diff --git a/link.py b/link.py\n+++ b/link.py\n@@ -1 +1 @@\n+outside\n"
        diff += "diff --git a/x b/../external/leak.py\n+++ b/../external/leak.py\n@@ -1 +1 @@\n+outside\n"
        bundle = evidence.build_evidence(self.repo, diff, targets=targets)
        self.assertIn("README.md:1 overview", bundle)
        self.assertIn("Uncovered", bundle)
        self.assertNotIn("outside", bundle)
        self.assertNotIn("secret", bundle)
        self.assertNotIn(str(self.repo.parent), bundle)

    def test_no_input_and_output_budget(self):
        self.assertEqual(evidence.build_evidence(self.repo, "", targets=[]), "")
        self.write("a.txt", "a\n" + "台" * 1024)
        with patch.object(evidence, "MAX_EVIDENCE_BYTES", 512):
            bundle = evidence.build_evidence(self.repo, "", targets=["a.txt", "a.txt"])
        self.assertLessEqual(len(bundle.encode("utf-8")), 512)
        self.assertEqual(bundle.count("a.txt:1 "), 1)
        self.assertIn("Uncovered", bundle)

    def test_clipped_patch_keeps_verified_lines_and_reports_gap(self):
        self.write("busy.js", "const a = 1;\nrun(a);\n")
        diff = "diff --git a/busy.js b/busy.js\n+++ b/busy.js\n@@ -1 +1,2 @@\n+const a = 1;\n"
        bundle = evidence.build_evidence(self.repo, diff + "# [truncated: omitted 1 line]\n", targets=[])
        self.assertIn("busy.js:1 const a = 1;", bundle)
        self.assertIn("Uncovered", bundle)

    def test_eof_pure_deletion_hunk_produces_numbered_excerpt(self):
        self.write("trim.py", "def keep():\n    a = 1\n    return a\n")
        diff = (
            "diff --git a/trim.py b/trim.py\n"
            "--- a/trim.py\n"
            "+++ b/trim.py\n"
            "@@ -1,5 +1,3 @@\n"
            " def keep():\n"
            "     a = 1\n"
            "     return a\n"
            "-def removed():\n"
            "-    return 0\n"
        )
        bundle = evidence.build_evidence(self.repo, diff, targets=[])
        self.assertIn("trim.py:1 def keep():", bundle)
        self.assertIn("trim.py:3     return a", bundle)
        self.assertNotIn("has no matching changed lines", bundle)


if __name__ == "__main__":
    unittest.main()
