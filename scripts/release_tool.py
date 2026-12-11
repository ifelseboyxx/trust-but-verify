#!/usr/bin/env python3
"""Standard-library release helper for trust-but-verify (tag verification and changelog notes)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER_TAG_RE = re.compile(
    rf"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-{_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*)?\Z",
    re.ASCII,
)
HEADING_RE = re.compile(r"^##\s+\[?v?([^\s\]]+)\]?(?:\s|$)")


def parse_semver_tag(tag: str) -> str:
    if not isinstance(tag, str) or not SEMVER_TAG_RE.match(tag):
        raise ValueError(f"invalid SemVer release tag (expected vX.Y.Z): {tag!r}")
    return tag[1:]


def read_plugin_version(repo_root: Path) -> str:
    plugin_path = repo_root / ".claude-plugin" / "plugin.json"
    data = json.loads(plugin_path.read_text(encoding="utf-8"))
    version = data.get("version")
    if not isinstance(version, str) or not SEMVER_TAG_RE.match(f"v{version}"):
        raise ValueError(f"missing or invalid SemVer version in {plugin_path}: {version!r}")
    return version


def verify_marketplace_no_duplicate_version(repo_root: Path) -> None:
    mp_path = repo_root / ".claude-plugin" / "marketplace.json"
    data = json.loads(mp_path.read_text(encoding="utf-8"))
    for entry in data.get("plugins") or []:
        if isinstance(entry, dict) and "version" in entry:
            raise ValueError(f"marketplace.json plugin entry must not duplicate version: {mp_path}")


def extract_changelog_section(changelog_text: str, version: str) -> str:
    lines = changelog_text.splitlines()
    collecting = False
    collected: list[str] = []
    for line in lines:
        m = HEADING_RE.match(line)
        if m:
            if collecting:
                break
            if m.group(1) == version:
                collecting = True
            continue
        if collecting:
            collected.append(line)
    if not collecting:
        raise ValueError(f"CHANGELOG.md has no section for version {version}")
    body = "\n".join(collected).strip()
    if not body:
        raise ValueError(f"CHANGELOG.md section for version {version} is empty")
    return body + "\n"


def verify_tag(repo_root: Path, tag: str) -> str:
    version = parse_semver_tag(tag)
    plugin_version = read_plugin_version(repo_root)
    if version != plugin_version:
        raise ValueError(f"tag {tag} does not match .claude-plugin/plugin.json version {plugin_version}")
    verify_marketplace_no_duplicate_version(repo_root)
    changelog_path = repo_root / "CHANGELOG.md"
    if not changelog_path.is_file():
        raise ValueError(f"missing {changelog_path}")
    extract_changelog_section(changelog_path.read_text(encoding="utf-8"), version)
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="trust-but-verify release helper")
    parser.add_argument("--repo", default=".", help="Repository root (default: .)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify-tag", help="Verify SemVer tag against plugin.json and CHANGELOG.md")
    p_verify.add_argument("tag")

    p_notes = sub.add_parser("extract-notes", help="Extract release notes section from CHANGELOG.md")
    p_notes.add_argument("tag")
    p_notes.add_argument("--out", default="", help="Optional output file path")

    args = parser.parse_args(argv)
    repo_root = Path(args.repo).resolve()
    try:
        if args.command == "verify-tag":
            version = verify_tag(repo_root, args.tag)
            print(f"Verified tag {args.tag} (version {version})")
            return 0
        if args.command == "extract-notes":
            version = verify_tag(repo_root, args.tag)
            notes = extract_changelog_section((repo_root / "CHANGELOG.md").read_text(encoding="utf-8"), version)
            if args.out:
                Path(args.out).write_text(notes, encoding="utf-8")
            else:
                sys.stdout.write(notes)
            return 0
    except (OSError, ValueError) as err:
        print(f"[release_tool] {err}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
