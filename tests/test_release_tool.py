"""Unit tests for scripts/release_tool.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(ROOT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ROOT_SCRIPTS))

import release_tool


class ReleaseToolTests(unittest.TestCase):
    def test_verify_tag_and_extract_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".claude-plugin").mkdir()
            (repo / ".claude-plugin" / "plugin.json").write_text(
                json.dumps({"name": "trust-but-verify", "version": "0.1.0"}), encoding="utf-8"
            )
            (repo / ".claude-plugin" / "marketplace.json").write_text(
                json.dumps({"name": "trust-but-verify", "plugins": [{"name": "trust-but-verify", "source": "./"}]}),
                encoding="utf-8",
            )
            (repo / "CHANGELOG.md").write_text(
                "# Changelog\n\n## [0.1.0] - 2026-12-11\n\n### Added\n\n- Initial release.\n",
                encoding="utf-8",
            )

            self.assertEqual(release_tool.verify_tag(repo, "v0.1.0"), "0.1.0")
            notes = release_tool.extract_changelog_section((repo / "CHANGELOG.md").read_text(encoding="utf-8"), "0.1.0")
            self.assertIn("Initial release.", notes)

            with self.assertRaises(ValueError):
                release_tool.verify_tag(repo, "v0.2.0")
            with self.assertRaises(ValueError):
                release_tool.verify_tag(repo, "0.1.0")
            for bad_tag in (
                "v0.1.0-..",
                "v0.1.0-01",
                "v0.1.0-rc..1",
                " v0.1.0",
                "v0.1.0 ",
                "v0.1.0\n",
                "v1.2.3-1\u0661",
                "v1.2\u0663.3",
            ):
                with self.assertRaises(ValueError):
                    release_tool.parse_semver_tag(bad_tag)
            self.assertEqual(release_tool.parse_semver_tag("v0.1.0-rc.1"), "0.1.0-rc.1")

            # Duplicate version in marketplace.json must fail.
            (repo / ".claude-plugin" / "marketplace.json").write_text(
                json.dumps({"name": "trust-but-verify", "plugins": [{"name": "trust-but-verify", "version": "0.1.0"}]}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                release_tool.verify_tag(repo, "v0.1.0")


if __name__ == "__main__":
    unittest.main()
