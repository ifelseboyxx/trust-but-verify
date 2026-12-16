"""Unit tests for scripts/release_tool.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.dont_write_bytecode = True

ROOT_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(ROOT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ROOT_SCRIPTS))

import release_tool


def _make_repo(tmp: str, version: str, changelog: str, *, plugins: object | None = None) -> Path:
    repo = Path(tmp)
    (repo / ".claude-plugin").mkdir(exist_ok=True)
    (repo / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "trust-but-verify", "version": version}), encoding="utf-8"
    )
    mp_plugins = [{"name": "trust-but-verify", "source": "./"}] if plugins is None else plugins
    (repo / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps({"name": "trust-but-verify", "plugins": mp_plugins}), encoding="utf-8"
    )
    (repo / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return repo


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

    def test_changelog_fences_linked_headings_unreleased_crlf_and_duplicates(self) -> None:
        changelog = (
            "# Changelog\r\n\r\n"
            "## [Unreleased]\r\n\r\n"
            "- Pending work.\r\n\r\n"
            "## [0.2.0](https://example.com/compare/v0.1.0...v0.2.0) - 2026-12-16\r\n\r\n"
            "### Fixed\r\n\r\n"
            "- Preserved fenced heading examples:\r\n\r\n"
            "```markdown\r\n"
            "## [0.1.0] - fake heading inside backtick fence\r\n"
            "```\r\n\r\n"
            "~~~\r\n"
            "## [0.1.0] - fake heading inside tilde fence\r\n"
            "~~~\r\n\r\n"
            "## [0.1.0] - 2026-12-11\r\n\r\n"
            "- Initial release.\r\n"
        )
        self.assertEqual(release_tool.first_released_version(changelog), "0.2.0")
        notes_020 = release_tool.extract_changelog_section(changelog, "0.2.0")
        self.assertIn("fake heading inside backtick fence", notes_020)
        self.assertIn("fake heading inside tilde fence", notes_020)
        self.assertNotIn("Initial release.", notes_020)

        notes_010 = release_tool.extract_changelog_section(changelog, "0.1.0")
        self.assertEqual(notes_010, "- Initial release.\n")

        dup_changelog = "# Changelog\n\n## [0.2.0]\n\n- A\n\n## [0.2.0]\n\n- B\n"
        with self.assertRaises(ValueError):
            release_tool.extract_changelog_section(dup_changelog, "0.2.0")

        empty_changelog = "# Changelog\n\n## [0.2.0]\n\n## [0.1.0]\n\n- A\n"
        with self.assertRaises(ValueError):
            release_tool.extract_changelog_section(empty_changelog, "0.2.0")

    def test_manifest_type_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_repo(tmp, "0.2.0", "# Changelog\n\n## [0.2.0]\n\n- Release.\n")
            (repo / ".claude-plugin" / "plugin.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(TypeError):
                release_tool.read_plugin_version(repo)
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(release_tool.main(["--repo", str(repo), "verify-tag", "v0.2.0"]), 1)
            self.assertIn("[release_tool]", err_buf.getvalue())

            (repo / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.2.0"}), encoding="utf-8")
            (repo / ".claude-plugin" / "marketplace.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(TypeError):
                release_tool.verify_marketplace_no_duplicate_version(repo)

            (repo / ".claude-plugin" / "marketplace.json").write_text(
                json.dumps({"plugins": {"name": "not-a-list"}}), encoding="utf-8"
            )
            with self.assertRaises(TypeError):
                release_tool.verify_marketplace_no_duplicate_version(repo)

            (repo / ".claude-plugin" / "marketplace.json").write_text(
                json.dumps({"plugins": ["bad"]}), encoding="utf-8"
            )
            with self.assertRaises(TypeError):
                release_tool.verify_marketplace_no_duplicate_version(repo)

    def test_main_cli_verify_and_extract_notes(self) -> None:
        changelog = "# Changelog\n\n## [0.2.0] - 2026-12-16\n\n### Changed\n\n- Hardened release tool.\n"
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_repo(tmp, "0.2.0", changelog)
            out_buf = io.StringIO()
            with redirect_stdout(out_buf):
                rc = release_tool.main(["--repo", str(repo), "verify-tag", "v0.2.0"])
            self.assertEqual(rc, 0)
            self.assertIn("Verified tag v0.2.0", out_buf.getvalue())

            notes_buf = io.StringIO()
            with redirect_stdout(notes_buf):
                rc = release_tool.main(["--repo", str(repo), "extract-notes", "v0.2.0"])
            self.assertEqual(rc, 0)
            self.assertIn("Hardened release tool.", notes_buf.getvalue())

            out_file = Path(tmp) / "notes.md"
            rc = release_tool.main(["--repo", str(repo), "extract-notes", "v0.2.0", "--out", str(out_file)])
            self.assertEqual(rc, 0)
            self.assertEqual(out_file.read_text(encoding="utf-8"), notes_buf.getvalue())

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc = release_tool.main(["--repo", str(repo), "verify-tag", "v9.9.9"])
            self.assertEqual(rc, 1)
            self.assertIn("[release_tool]", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
