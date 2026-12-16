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
HEADING_RE = re.compile(r"^##\s+(?:\[v?([^\s\]]+)\](?:\([^)]*\))?|v?([^\s\[]+))(?:\s|$)")
FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def parse_semver_tag(tag: str) -> str:
    if not isinstance(tag, str) or not SEMVER_TAG_RE.match(tag):
        raise ValueError(f"invalid SemVer release tag (expected vX.Y.Z): {tag!r}")
    return tag[1:]


def read_plugin_version(repo_root: Path) -> str:
    plugin_path = repo_root / ".claude-plugin" / "plugin.json"
    data = json.loads(plugin_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"invalid JSON object in {plugin_path}")
    version = data.get("version")
    if not isinstance(version, str) or not SEMVER_TAG_RE.match(f"v{version}"):
        raise ValueError(f"missing or invalid SemVer version in {plugin_path}: {version!r}")
    return version


def verify_marketplace_no_duplicate_version(repo_root: Path) -> None:
    mp_path = repo_root / ".claude-plugin" / "marketplace.json"
    data = json.loads(mp_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"invalid JSON object in {mp_path}")
    plugins = data.get("plugins")
    if plugins is None:
        plugins = []
    if not isinstance(plugins, list):
        raise TypeError(f"marketplace.json 'plugins' must be a list: {mp_path}")
    for entry in plugins:
        if not isinstance(entry, dict):
            raise TypeError(f"marketplace.json plugin entry must be an object: {mp_path}")
        if "version" in entry:
            raise ValueError(f"marketplace.json plugin entry must not duplicate version: {mp_path}")


def _iter_changelog_headings(lines: list[str]) -> list[tuple[int, str]]:
    headings: list[tuple[int, str]] = []
    fence = ""
    for idx, line in enumerate(lines):
        stripped = line.lstrip()
        if fence:
            if stripped.startswith(fence) and stripped.rstrip().strip(fence[0]) == "":
                fence = ""
            continue
        m_fence = FENCE_OPEN_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not (marker[0] == "`" and "`" in line[m_fence.end() :]):
                fence = marker
                continue
        m_head = HEADING_RE.match(line)
        if m_head:
            headings.append((idx, m_head.group(1) or m_head.group(2)))
    return headings


def first_released_version(changelog_text: str) -> str:
    for _, heading_ver in _iter_changelog_headings(changelog_text.splitlines()):
        if heading_ver.lower() == "unreleased":
            continue
        return heading_ver
    raise ValueError("CHANGELOG.md has no released version section")


def extract_changelog_section(changelog_text: str, version: str) -> str:
    lines = changelog_text.splitlines()
    headings = _iter_changelog_headings(lines)
    matches = [pos for pos, (_, heading_ver) in enumerate(headings) if heading_ver == version]
    if not matches:
        raise ValueError(f"CHANGELOG.md has no section for version {version}")
    if len(matches) > 1:
        raise ValueError(f"CHANGELOG.md has duplicate sections for version {version}")
    pos = matches[0]
    start_line = headings[pos][0] + 1
    end_line = headings[pos + 1][0] if pos + 1 < len(headings) else len(lines)
    body = "\n".join(lines[start_line:end_line]).strip()
    if not body:
        raise ValueError(f"CHANGELOG.md section for version {version} is empty")
    return body + "\n"


def _verify_and_extract(repo_root: Path, tag: str) -> tuple[str, str]:
    version = parse_semver_tag(tag)
    plugin_version = read_plugin_version(repo_root)
    if version != plugin_version:
        raise ValueError(f"tag {tag} does not match .claude-plugin/plugin.json version {plugin_version}")
    verify_marketplace_no_duplicate_version(repo_root)
    changelog_path = repo_root / "CHANGELOG.md"
    if not changelog_path.is_file():
        raise ValueError(f"missing {changelog_path}")
    notes = extract_changelog_section(changelog_path.read_text(encoding="utf-8"), version)
    return version, notes


def verify_tag(repo_root: Path, tag: str) -> str:
    version, _ = _verify_and_extract(repo_root, tag)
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
            _, notes = _verify_and_extract(repo_root, args.tag)
            if args.out:
                Path(args.out).write_text(notes, encoding="utf-8")
            else:
                sys.stdout.write(notes)
            return 0
    except (OSError, TypeError, ValueError) as err:
        print(f"[release_tool] {err}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
