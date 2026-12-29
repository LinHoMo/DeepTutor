"""个人项目收编（adopt）的零字节改动保证。

收编只加身份层，绝不动既有数据：release 链绑定哈希、S002 提取层不可复现、
个人层 wikilink 依赖现有位置——任何字节改动都会断链或丢内容。
"""

import json
import tempfile
import unittest
from pathlib import Path

from funnelread.core.store import sha256_file
from funnelread.projects.migrate import adopt_category
from funnelread.projects.personal import load_project


def _legacy_category(root: Path) -> Path:
    """搭一个最小 0.x 类别目录（sources/extracted/single/quality/obsidian/个人层）。"""
    (root / "sources").mkdir(parents=True)
    (root / "sources" / "S900-book.md").write_text("# 书\n\n正文。\n", encoding="utf-8")
    extract = root / "extracted" / "some-slug"
    extract.mkdir(parents=True)
    (extract / "manifest.json").write_text(json.dumps({
        "source_id": "S900", "title": "书",
        "statistics": {"chapter_count": 1, "paragraph_count": 1},
        "extraction": {"backend": "text"},
    }, ensure_ascii=False), encoding="utf-8")
    (extract / "content.md").write_text(
        "<!-- S900#C001 -->\n# 章\n\n<!-- S900#C001-P0001 -->\n正文。\n", encoding="utf-8")
    (root / "single").mkdir()
    (root / "single" / "01-书.json").write_text('{"schema_version":"1.3"}', encoding="utf-8")
    (root / "quality").mkdir()
    personal = root / "obsidian" / "个人层"
    personal.mkdir(parents=True)
    (personal / "01 我的批注.md").write_text("我自己写的批注", encoding="utf-8")
    return root


class TestAdopt(unittest.TestCase):
    def test_adopt_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _legacy_category(Path(tmp) / "cat")
            before = {p.relative_to(root).as_posix(): sha256_file(p)
                      for p in root.rglob("*") if p.is_file()}
            report = adopt_category(root, title="我的书")
            self.assertTrue(report["byte_identical"])
            after = {p.relative_to(root).as_posix(): sha256_file(p)
                     for p in root.rglob("*") if p.is_file()
                     and p.relative_to(root).as_posix() != "project.json"}
            # 既有文件必须逐字节不变；允许按 0.x 策略补齐缺失的个人层模板
            for rel, digest in before.items():
                self.assertEqual(after.get(rel), digest, f"既有文件被改动: {rel}")
            self.assertTrue(set(before) <= set(after))
            self.assertEqual(report["added"], sorted(set(after) - set(before)))

    def test_personal_layer_maps_to_existing_no_duplication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _legacy_category(Path(tmp) / "cat")
            adopt_category(root, title="我的书")
            proj = load_project(root)
            # 映射到既有个人层，不新建 mine/、不复制内容
            self.assertEqual(proj.mine_dir(), root / "obsidian" / "个人层")
            self.assertFalse((root / "mine").exists())
            self.assertEqual((proj.mine_dir() / "01 我的批注.md").read_text(encoding="utf-8"),
                             "我自己写的批注")

    def test_slug_named_extracted_dir_is_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _legacy_category(Path(tmp) / "cat")
            adopt_category(root, title="我的书")
            proj = load_project(root)
            self.assertEqual(proj.extracted_dir("S900").name, "some-slug")

    def test_dry_run_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _legacy_category(Path(tmp) / "cat")
            report = adopt_category(root, dry_run=True)
            self.assertTrue(report["dry_run"])
            self.assertFalse((root / "project.json").exists())

    def test_double_adopt_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _legacy_category(Path(tmp) / "cat")
            adopt_category(root, title="我的书")
            with self.assertRaises(FileExistsError):
                adopt_category(root, title="我的书")

    def test_sources_registered_from_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _legacy_category(Path(tmp) / "cat")
            adopt_category(root, title="我的书")
            proj = load_project(root)
            self.assertEqual([s["source_id"] for s in proj.manifest.sources], ["S900"])
            self.assertEqual(proj.manifest.status, "read")


if __name__ == "__main__":
    unittest.main()
