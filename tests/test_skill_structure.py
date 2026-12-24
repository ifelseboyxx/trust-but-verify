"""Repository-level skill structure, manifest, hygiene, and README parity validation."""

from __future__ import annotations

import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[1]
ROOT_SCRIPTS = REPO_ROOT / "scripts"
if str(ROOT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(ROOT_SCRIPTS))

import release_tool

SKILL_NAME = "trust-but-verify"
SKILL_DIR = REPO_ROOT / "skills" / SKILL_NAME
SKILL_MD = SKILL_DIR / "SKILL.md"
MAX_SKILL_MD_BYTES = 20_000
MAX_DESCRIPTION_CHARS = 1024
MAX_PY_SOURCE_LINES = 500
HOST_PATH_RE = re.compile(r"(?:/Users/[A-Za-z0-9._-]+|C:\\Users\\[A-Za-z0-9._-]+)")
SECRET_LEAK_RE = re.compile(r"\b(?:gh[pou]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|AKIA[0-9A-Z]{16})\b")
IGNORED_SCAN_DIRS = frozenset(
    {
        ".git",
        ".scratch",
        ".ruff_cache",
        ".pytest_cache",
        ".mypy_cache",
        ".venv",
        "venv",
        "__pycache__",
    }
)
IGNORED_SCAN_FILES = frozenset({".DS_Store"})


def _iter_repo_files() -> list[Path]:
    results: list[Path] = []
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_SCAN_DIRS)
        root_path = Path(root)
        for name in sorted(files):
            if name not in IGNORED_SCAN_FILES:
                results.append(root_path / name)
    return results


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError("SKILL.md must start with YAML frontmatter delimiter '---'")
    end_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx == -1:
        raise AssertionError("SKILL.md frontmatter is missing closing '---'")
    fm_lines = lines[1:end_idx]
    fm: dict[str, str] = {}
    for line in fm_lines:
        if not line.strip() or line.strip().startswith("#"):
            continue
        if ":" in line and not line[0].isspace():
            key, _, val = line.partition(":")
            fm[key.strip()] = val.strip().strip('"').strip("'")
    return fm, "\n".join(fm_lines)


def _extract_heading_levels_and_code_blocks(md_text: str) -> tuple[list[int], list[tuple[str, str]]]:
    levels: list[int] = []
    blocks: list[tuple[str, str]] = []
    in_fence = False
    fence_marker = ""
    fence_lang = ""
    current_body: list[str] = []
    for line in md_text.splitlines():
        stripped = line.lstrip()
        if not in_fence:
            m_fence = re.match(r"^(`{3,}|~{3,})([A-Za-z0-9_-]*)", stripped)
            if m_fence:
                in_fence = True
                fence_marker = m_fence.group(1)
                fence_lang = m_fence.group(2).lower()
                current_body = []
                continue
            m_head = re.match(r"^(#{1,6})\s+", line)
            if m_head:
                levels.append(len(m_head.group(1)))
        else:
            if stripped.startswith(fence_marker) and stripped.strip() == fence_marker:
                in_fence = False
                blocks.append((fence_lang, "\n".join(current_body)))
                current_body = []
            else:
                current_body.append(line)
    if in_fence:
        raise AssertionError("unclosed fenced code block in README")
    return levels, blocks


def _diagram_descriptions(path: Path) -> dict[str, str]:
    labels: dict[str, str] = {}
    lens = ""
    for node in ET.parse(path).iter("{http://www.w3.org/2000/svg}text"):
        if node.get("class") == "lens-slug":
            lens = (node.text or "").strip()
            if not lens or lens in labels:
                raise AssertionError(f"{path.name}: missing or duplicate Lens ID {lens!r}")
            labels[lens] = ""
        elif node.get("class") in {"lens-gloss", "lens-desc"}:
            labels[lens] += " " + "".join(node.itertext())
    return labels


def _group_sizes(text: str) -> list[tuple[int, int]]:
    """Return the stated and the listed number of Lenses for each group in a guide or diagram."""
    start = r'^## [^\n]*[(（]|class="grp-name">[^<\n]*· '
    groups = re.findall(rf"(?:{start})(\d+)(.*?)(?={start}|^## |\Z)", text, re.MULTILINE | re.DOTALL)
    listed = re.compile(r'^\| `[a-z-]+` \||class="lens-slug"', re.MULTILINE)
    return [(int(stated), len(listed.findall(body))) for stated, body in groups]


class SkillStructureTests(unittest.TestCase):
    def test_skill_frontmatter_and_size(self) -> None:
        raw_bytes = SKILL_MD.read_bytes()
        self.assertLess(len(raw_bytes), MAX_SKILL_MD_BYTES, "SKILL.md exceeds 20,000 bytes")
        text = raw_bytes.decode("utf-8")
        fm, raw_fm = _parse_frontmatter(text)

        self.assertEqual(fm.get("name"), SKILL_NAME)
        self.assertEqual(SKILL_DIR.name, SKILL_NAME)
        desc = fm.get("description", "")
        self.assertTrue(desc, "SKILL.md description must be non-empty")
        self.assertLessEqual(len(desc), MAX_DESCRIPTION_CHARS)
        self.assertEqual(fm.get("disable-model-invocation"), "true")
        self.assertNotIn("policy:", raw_fm, "SKILL.md frontmatter must not contain policy:")
        self.assertNotIn("version:", raw_fm, "SKILL.md must not duplicate version")

    def test_skill_directory_strict_whitelist(self) -> None:
        files = sorted(p for p in SKILL_DIR.rglob("*") if p.is_file())
        self.assertTrue(files, "skill directory must not be empty")
        for path in files:
            rel = path.relative_to(SKILL_DIR).as_posix()
            self.assertNotIn("__pycache__", rel, f"bytecode cache forbidden in skill dir: {rel}")
            self.assertNotIn("__tests__", rel, f"tests forbidden in skill dir: {rel}")
            allowed = (
                rel == "SKILL.md"
                or rel == "agents/openai.yaml"
                or (rel.startswith("references/") and rel.endswith(".md") and rel.count("/") == 1)
                or (rel.startswith("scripts/") and rel.endswith(".py") and rel.count("/") == 1)
            )
            self.assertTrue(allowed, f"unexpected file inside distribution skill directory: {rel}")

    def test_skill_links_and_script_references_exist(self) -> None:
        link_re = re.compile(r"\[[^\]]+\]\(([^)#]*)(?:#([^)]+))?\)")
        script_re = re.compile(r"python3\s+<skill_dir>/(scripts/[A-Za-z0-9_.-]+\.py)")
        md_files = [SKILL_MD] + sorted((SKILL_DIR / "references").glob("*.md"))
        for md in md_files:
            text = md.read_text(encoding="utf-8")
            for m in link_re.finditer(text):
                href = m.group(1).strip()
                if href.startswith(("http://", "https://", "mailto:", "file:///")):
                    continue
                target = (md.parent / href).resolve() if href else md
                self.assertTrue(target.exists(), f"broken relative link in {md.relative_to(REPO_ROOT)}: {href}")
                if anchor := m.group(2):
                    headings = re.findall(r"^#{1,6} (.+)$", target.read_text(encoding="utf-8"), re.MULTILINE)
                    anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
                    self.assertIn(anchor, anchors, f"missing heading in {target.name}: {anchor}")
            for m in script_re.finditer(text):
                script_target = (SKILL_DIR / m.group(1)).resolve()
                self.assertTrue(script_target.is_file(), f"missing script ref in {md.name}: {m.group(1)}")

    def test_lens_catalog_matches_distribution_and_bilingual_guides(self) -> None:
        skill = SKILL_MD.read_text(encoding="utf-8")
        lenses = []
        for ref in (SKILL_DIR / "references").glob("lenses-*.md"):
            entry = next(line for line in skill.splitlines() if f"](references/{ref.name})" in line)
            for lens in re.findall(r"^## `([a-z-]+)`", ref.read_text(encoding="utf-8"), re.MULTILINE):
                self.assertIn(f"`{lens}`", entry, ref.name)
                lenses.append(lens)
        self.assertEqual(len(lenses), len(set(lenses)))
        self.assertIn(f"{len(lenses)} lenses", skill.split("---", 2)[1].lower())

        for suffix in ("", ".zh-CN"):
            guide = REPO_ROOT / f"docs/lenses{suffix}.md"
            rows = re.findall(r"^\| `([a-z-]+)` \| (.+) \|$", guide.read_text(encoding="utf-8"), re.MULTILINE)
            self.assertCountEqual(lenses, [lens for lens, _ in rows], guide.name)
            self._check_lens_descriptions(guide, dict(rows))
            for name in ("architecture", "lenses"):
                path = REPO_ROOT / f"assets/{name}{suffix}.svg"
                labels = _diagram_descriptions(path)
                self.assertCountEqual(lenses, labels, path.name)
                self._check_lens_descriptions(path, labels)

    def test_stated_counts_match_the_catalog(self) -> None:
        references = sorted((SKILL_DIR / "references").glob("*.md"))
        criteria = "\n".join(path.read_text(encoding="utf-8") for path in references)
        lenses = set(re.findall(r"^## `([a-z-]+)`", criteria, re.MULTILINE))
        patterns = ("*.md", "docs/*.md", "assets/*.svg", ".claude-plugin/*.json")
        sources = [SKILL_MD, *(path for pattern in patterns for path in sorted(REPO_ROOT.glob(pattern)))]
        for path in sources:
            if path.name == "CHANGELOG.md":
                continue
            text = path.read_text(encoding="utf-8")
            with self.subTest(source=path.relative_to(REPO_ROOT).as_posix()):
                # No group reaches ten Lenses, so two digits always count the whole catalog.
                totals = re.findall(r"(\d{2,})[ -]?个?(?:具名审查| ?named| ?review)* ?(?:[Ll]ens|透镜)", text)
                self.assertLessEqual(set(totals), {str(len(lenses))})
                files = re.findall(r"(\d+) (?:份 )?`references/\*\.md`", text)
                self.assertLessEqual(set(files), {str(len(references))})
                for stated, listed in _group_sizes(text):
                    self.assertEqual(stated, listed)
        for stated, entry in re.findall(
            r"^- \*\*[^*\n]+ \((\d+)\)\*\* (.+)$", SKILL_MD.read_text(encoding="utf-8"), re.MULTILINE
        ):
            self.assertEqual(int(stated), len(set(re.findall(r"`([a-z-]+)`", entry)) & lenses), entry)

    def _check_lens_descriptions(self, path: Path, labels: dict[str, str]) -> None:
        terms = {
            "code-review": (
                ("cli output|cli stdout", "task status", "caller|consumer"),
                ("CLI 输出契约", "任务状态", "调用方|调用者"),
            ),
            "agent-docs": (("skill", r"AGENTS\.md", "load", "step"), ("Skill", r"AGENTS\.md", "加载", "步")),
            "security": (("access scope", "input"), ("授权范围", "输入")),
            "ripple": (("cross-module|effects", "entry points"), ("跨模块", "入口")),
            "ux-friction": (("undo", "recovery"), ("撤销", "恢复")),
            "web-ui": (("keyboard", "layout"), ("键盘", "布局")),
            "motion": (("interrupt", "focus"), ("中断|打断", "焦点")),
            "app-ui": (("native", "navigation", "permission", "lifecycle"), ("原生", "导航", "权限", "生命周期")),
            "web-performance": (("loading", "response|responsiveness", "shift|stability"), ("加载", "响应", "布局")),
        }
        for lens, description in labels.items():
            self.assertTrue(description.strip(), f"{path.name}: missing description for {lens}")
        for lens, (english, chinese) in terms.items():
            with self.subTest(source=path.name, lens=lens):
                self.assertIn(lens, labels)
                for pattern in chinese if ".zh-CN." in path.name else english:
                    self.assertRegex(labels[lens], re.compile(pattern, re.IGNORECASE))

    def test_platform_routes_in_skill_and_guides(self) -> None:
        tables: dict[str, list[tuple[set[str], set[str]]]] = {}
        for path in (SKILL_MD, REPO_ROOT / "docs/lenses.md", REPO_ROOT / "docs/lenses.zh-CN.md"):
            with self.subTest(source=path.name):
                text = path.read_text(encoding="utf-8")
                rows = re.findall(r"^\| ([^|\n]+) \| ([^|\n]+) \| ([^|\n]+) \|$", text, re.MULTILINE)
                ids = [(re.findall(r"`([a-z-]+)`", row[1]), re.findall(r"`([a-z-]+)`", row[2])) for row in rows]
                tables[path.name] = [(set(default), set(added)) for default, added in ids]
                routes = {row[0]: default for row, (default, _) in zip(rows, ids)}
                self.assertEqual(tables[path.name], tables["SKILL.md"], "routes must match SKILL.md Step 2")
                native = "原生应用交互" if ".zh-CN." in path.name else "Native app interaction"
                self.assertCountEqual(routes.get("Web / H5", []), ["web-ui", "ux-friction"])
                self.assertCountEqual(routes.get(native, []), ["app-ui", "ux-friction", "ripple"])

    def test_claude_plugin_manifests_and_single_version_source(self) -> None:
        plugin_path = REPO_ROOT / ".claude-plugin" / "plugin.json"
        mp_path = REPO_ROOT / ".claude-plugin" / "marketplace.json"
        plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
        mp = json.loads(mp_path.read_text(encoding="utf-8"))

        self.assertEqual(plugin.get("name"), SKILL_NAME)
        version = str(plugin.get("version") or "")
        self.assertEqual(release_tool.parse_semver_tag(f"v{version}"), version)
        for req_key in ("description", "license", "repository"):
            self.assertTrue(plugin.get(req_key), f"plugin.json missing {req_key}")
        self.assertTrue(isinstance(plugin.get("author"), dict) and plugin["author"].get("name"))

        self.assertEqual(mp.get("name"), SKILL_NAME)
        self.assertTrue(isinstance(mp.get("owner"), dict) and mp["owner"].get("name"))
        plugins = mp.get("plugins")
        self.assertTrue(isinstance(plugins, list) and len(plugins) == 1)
        entry = plugins[0]
        self.assertEqual(entry.get("name"), SKILL_NAME)
        self.assertEqual(entry.get("source"), "./")
        self.assertTrue(entry.get("description"))
        self.assertNotIn("version", entry, "marketplace.json must not duplicate version")

    def test_lens_criteria_leave_the_last_line_to_the_brief(self) -> None:
        # The runner accepts a clean section only when it ends with `No findings`.
        for path in sorted((SKILL_DIR / "references").glob("lenses-*.md")):
            with self.subTest(source=path.name):
                claims = re.findall(r"(?i)\b(?:conclude|end(?:ing)?|finish) with\b.*", path.read_text(encoding="utf-8"))
                self.assertEqual(claims, [])

    def test_documented_gates_cover_ci_lint_commands(self) -> None:
        ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        commands = re.findall(r"uvx ruff@\S+ .+", ci)
        self.assertTrue(commands, "expected Ruff commands in ci.yml")
        for name in ("AGENTS.md", "CONTRIBUTING.md", "RELEASING.md"):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            for command in commands:
                self.assertTrue(command in text, f"{name} omits a check that CI requires: {command}")

    def test_python_files_under_line_limit_and_no_private_leakage(self) -> None:
        for base in (SKILL_DIR / "scripts", REPO_ROOT / "scripts"):
            for py_file in sorted(base.glob("*.py")):
                line_count = len(py_file.read_text(encoding="utf-8").splitlines())
                self.assertLessEqual(
                    line_count,
                    MAX_PY_SOURCE_LINES,
                    f"{py_file.relative_to(REPO_ROOT)} has {line_count} lines (limit {MAX_PY_SOURCE_LINES})",
                )

        raw_forbidden = os.environ.get("TBV_FORBIDDEN_TOKENS", "")
        extra_forbidden = [t.strip().lower() for t in raw_forbidden.split(",") if t.strip()]
        for path in _iter_repo_files():
            rel = path.relative_to(REPO_ROOT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            if rel != "tests/test_skill_structure.py":
                self.assertIsNone(HOST_PATH_RE.search(text), f"hardcoded local home path found in {rel}")
            if not rel.startswith("tests/"):
                self.assertIsNone(SECRET_LEAK_RE.search(text), f"possible secret literal found in {rel}")
            lowered = text.lower()
            for token in extra_forbidden:
                self.assertNotIn(token, lowered, f"forbidden token {token!r} found in {rel}")

    def test_bilingual_docs_heading_code_and_svg_parity(self) -> None:
        doc_pairs = (
            ("README.md", "README.zh-CN.md", 1),
            ("docs/lenses.md", "docs/lenses.zh-CN.md", 1),
            ("docs/architecture.md", "docs/architecture.zh-CN.md", 1),
        )
        link_re = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)")
        img_re = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
        referenced_assets: set[Path] = set()

        for en_rel, zh_rel, expected_imgs in doc_pairs:
            en_path = REPO_ROOT / en_rel
            zh_path = REPO_ROOT / zh_rel
            self.assertTrue(en_path.is_file(), f"missing {en_rel}")
            self.assertTrue(zh_path.is_file(), f"missing {zh_rel}")

            en_text = en_path.read_text(encoding="utf-8")
            zh_text = zh_path.read_text(encoding="utf-8")
            self.assertIn(Path(zh_rel).name, en_text)
            self.assertIn(Path(en_rel).name, zh_text)

            en_levels, en_blocks = _extract_heading_levels_and_code_blocks(en_text)
            zh_levels, zh_blocks = _extract_heading_levels_and_code_blocks(zh_text)
            self.assertEqual(en_levels, zh_levels, f"{en_rel} and {zh_rel} heading hierarchies must match")
            self.assertEqual(
                [lang for lang, _ in en_blocks],
                [lang for lang, _ in zh_blocks],
                f"{en_rel} and {zh_rel} fenced code block languages must match",
            )
            for idx, ((lang, en_body), (_, zh_body)) in enumerate(zip(en_blocks, zh_blocks)):
                if lang in ("bash", "sh", "zsh"):
                    self.assertEqual(en_body, zh_body, f"{en_rel} vs {zh_rel} shell block #{idx + 1} must match")
                elif lang == "json":
                    en_obj = json.loads(en_body)
                    zh_obj = json.loads(zh_body)
                    self._assert_json_schema_parity(en_obj, zh_obj, f"{en_rel} vs {zh_rel} json block #{idx + 1}")
                elif lang in ("text", "markdown"):
                    self.assertTrue(
                        any("\u4e00" <= ch <= "\u9fff" for ch in zh_body),
                        f"{zh_rel} localized {lang} block #{idx + 1} should contain Chinese copy",
                    )

            for p, text in ((en_path, en_text), (zh_path, zh_text)):
                for m in link_re.finditer(text):
                    href = m.group(1).strip()
                    if href.startswith(("http://", "https://", "mailto:")):
                        continue
                    self.assertTrue((p.parent / href).resolve().exists(), f"broken link in {p.name}: {href}")

            en_imgs = [
                href
                for m in img_re.finditer(en_text)
                if not (href := m.group(1).strip()).startswith(("http://", "https://"))
            ]
            zh_imgs = [
                href
                for m in img_re.finditer(zh_text)
                if not (href := m.group(1).strip()).startswith(("http://", "https://"))
            ]
            self.assertEqual(len(en_imgs), expected_imgs, f"{en_rel} expected {expected_imgs} local SVG(s)")
            self.assertEqual(len(en_imgs), len(zh_imgs), f"{en_rel} and {zh_rel} image counts must match")

            for en_img, zh_img in zip(en_imgs, zh_imgs):
                self.assertTrue(
                    en_img.endswith(".svg") and not en_img.endswith(".zh-CN.svg"),
                    f"{en_rel} must use English SVG: {en_img}",
                )
                expected_zh = f"{en_img[:-4]}.zh-CN.svg"
                self.assertEqual(zh_img, expected_zh, f"{zh_rel} must use {expected_zh}, got {zh_img}")
                en_asset = (en_path.parent / en_img).resolve()
                zh_asset = (zh_path.parent / zh_img).resolve()
                self.assertTrue(en_asset.is_file(), f"missing English SVG asset: {en_img}")
                self.assertTrue(zh_asset.is_file(), f"missing Chinese SVG asset: {zh_img}")
                referenced_assets.add(en_asset)
                referenced_assets.add(zh_asset)

        asset_svgs = sorted((REPO_ROOT / "assets").glob("*.svg"))
        self.assertEqual(len(asset_svgs), 6, "assets/ must contain the 6 bilingual SVG diagrams")
        for svg_path in asset_svgs:
            svg_text = svg_path.read_text(encoding="utf-8")
            root = ET.fromstring(svg_text)
            self.assertTrue(root.tag.endswith("svg"), f"invalid SVG root element in {svg_path.name}")
            self.assertIn(svg_path.resolve(), referenced_assets, f"unreferenced SVG asset: assets/{svg_path.name}")
            if svg_path.name.endswith(".zh-CN.svg"):
                self.assertTrue(
                    any("\u4e00" <= ch <= "\u9fff" for ch in svg_text),
                    f"Chinese SVG must contain Chinese copy: assets/{svg_path.name}",
                )

    def _assert_json_schema_parity(self, en_val: object, zh_val: object, ctx: str) -> None:
        self.assertIs(type(en_val), type(zh_val), f"{ctx}: type mismatch {type(en_val)} vs {type(zh_val)}")
        if isinstance(en_val, dict) and isinstance(zh_val, dict):
            self.assertEqual(set(en_val), set(zh_val), f"{ctx}: keys differ")
            for k in en_val:
                self._assert_json_schema_parity(en_val[k], zh_val[k], f"{ctx}.{k}")
        elif isinstance(en_val, list) and isinstance(zh_val, list):
            self.assertEqual(len(en_val), len(zh_val), f"{ctx}: list length mismatch")
            for i, (a, b) in enumerate(zip(en_val, zh_val)):
                self._assert_json_schema_parity(a, b, f"{ctx}[{i}]")

    def test_zero_emoji_changelog_parity_openai_yaml_and_pinned_workflows(self) -> None:
        emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
        for path in _iter_repo_files():
            rel = path.relative_to(REPO_ROOT).as_posix()
            if path.suffix == ".png":
                self.assertTrue(path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), f"invalid PNG signature: {rel}")
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertIsNone(emoji_re.search(text), f"emoji found in tracked file: {rel}")

        plugin_ver = release_tool.read_plugin_version(REPO_ROOT)
        self.assertEqual(release_tool.verify_tag(REPO_ROOT, f"v{plugin_ver}"), plugin_ver)
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertEqual(
            release_tool.first_released_version(changelog),
            plugin_ver,
            "top released CHANGELOG.md section must match .claude-plugin/plugin.json version",
        )

        openai_yaml = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")
        for req in (
            "interface:",
            "display_name:",
            "short_description:",
            "default_prompt:",
            "allow_implicit_invocation: false",
        ):
            self.assertIn(req, openai_yaml)
        blurb = re.search(r"^  short_description: (.+)$", openai_yaml, re.MULTILINE)
        self.assertIn(len(blurb[1].strip("\"'")), range(25, 65), "Codex asks for a 25-64 character short_description")

        sha_uses_re = re.compile(r"^\s*(?:-\s*)?uses:\s+([^\s#]+)", re.MULTILINE)
        wf_files = sorted(p for p in (REPO_ROOT / ".github" / "workflows").iterdir() if p.suffix in (".yml", ".yaml"))
        actions_dir = REPO_ROOT / ".github" / "actions"
        action_files = (
            sorted(p for p in actions_dir.rglob("*") if p.is_file() and p.name in ("action.yml", "action.yaml"))
            if actions_dir.is_dir()
            else []
        )
        self.assertTrue(wf_files, "expected GitHub workflow files")
        for wf in wf_files:
            wf_text = wf.read_text(encoding="utf-8")
            self.assertIn("permissions:", wf_text, f"{wf.name} must declare explicit permissions")
        for gh_file in wf_files + action_files:
            rel_gh = gh_file.relative_to(REPO_ROOT).as_posix()
            for m in sha_uses_re.finditer(gh_file.read_text(encoding="utf-8")):
                ref = m.group(1).strip("'\"")
                if ref.startswith("./"):
                    local_target = (REPO_ROOT / ref[2:]).resolve()
                    has_action = (
                        local_target.is_file()
                        or (local_target / "action.yml").is_file()
                        or (local_target / "action.yaml").is_file()
                    )
                    self.assertTrue(has_action, f"{rel_gh} references missing local action: {ref}")
                    continue
                self.assertRegex(ref, r"@[0-9a-f]{40}$", f"{rel_gh} action must be pinned to 40-char SHA: {ref}")


if __name__ == "__main__":
    unittest.main()
