#!/usr/bin/env python3
"""Docling 后端：归页、标题层级、表格导出的回归测试（不依赖 docling 本体）。"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from ingest.extract_pdf import docling_items_to_pages  # noqa: E402

DOCLING_INSTALLED = importlib.util.find_spec("docling") is not None


class FakeLabel:
    def __init__(self, value):
        self.value = value


class FakeProv:
    def __init__(self, page_no):
        self.page_no = page_no


class FakeItem:
    def __init__(self, text="", label="text", page=1, markdown=None):
        self.text = text
        self.label = FakeLabel(label)
        self.prov = [FakeProv(page)] if page else []
        if markdown is not None:
            self.export_to_markdown = lambda: markdown


class FakeDocument:
    def __init__(self, entries):
        self._entries = entries

    def iterate_items(self):
        return iter(self._entries)


class DoclingPageTests(unittest.TestCase):
    def test_items_are_grouped_by_their_own_page(self):
        document = FakeDocument(
            [
                (FakeItem("第一页正文", page=1), 1),
                (FakeItem("第二页正文", page=2), 1),
            ]
        )
        pages, counters = docling_items_to_pages(document, 1, 2)
        self.assertEqual(set(pages), {1, 2})
        self.assertIn("第一页正文", pages[1])
        self.assertIn("第二页正文", pages[2])
        self.assertEqual(counters["items"], 2)

    def test_heading_level_becomes_markdown_hashes(self):
        document = FakeDocument([(FakeItem("第 1 章", label="section_header", page=1), 2)])
        pages, _ = docling_items_to_pages(document, 1, 1)
        self.assertTrue(pages[1].startswith("## 第 1 章"))

    def test_heading_depth_is_capped(self):
        document = FakeDocument([(FakeItem("很深的标题", label="section_header", page=1), 6)])
        pages, _ = docling_items_to_pages(document, 1, 1)
        self.assertTrue(pages[1].startswith("### 很深的标题"))

    def test_table_uses_markdown_export(self):
        document = FakeDocument(
            [(FakeItem("表 5-1", label="table", page=3, markdown="| 项 | 值 |\n|---|---|\n| A | 1 |"), 1)]
        )
        pages, counters = docling_items_to_pages(document, 1, 5)
        self.assertIn("| A | 1 |", pages[3])
        self.assertEqual(counters["tables"], 1)

    def test_picture_is_counted_but_not_inlined(self):
        document = FakeDocument([(FakeItem("图 5-1", label="picture", page=3), 1)])
        pages, counters = docling_items_to_pages(document, 1, 5)
        self.assertEqual(counters["pictures"], 1)
        self.assertNotIn(3, pages)

    def test_item_without_page_falls_back_to_first_page(self):
        document = FakeDocument([(FakeItem("无页码条目", page=None), 1)])
        pages, counters = docling_items_to_pages(document, 2, 3)
        self.assertIn("无页码条目", pages[2])
        self.assertEqual(counters["unpaged"], 1)

    def test_page_range_filter_drops_outside_pages(self):
        document = FakeDocument(
            [
                (FakeItem("范围内", page=2), 1),
                (FakeItem("范围外", page=5), 1),
            ]
        )
        pages, _ = docling_items_to_pages(document, 1, 3)
        self.assertIn("范围内", pages[2])
        self.assertNotIn(5, pages)

    def test_blank_items_are_skipped(self):
        document = FakeDocument([(FakeItem("   ", page=1), 1), (FakeItem("实文本", page=1), 1)])
        pages, counters = docling_items_to_pages(document, 1, 1)
        self.assertEqual(counters["items"], 1)
        self.assertEqual(pages[1].strip(), "实文本")


class DoclingCliTests(unittest.TestCase):
    @unittest.skipIf(DOCLING_INSTALLED, "本机已安装 docling，缺依赖提示路径不适用")
    def test_missing_dependency_message_is_actionable(self):
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "fake.pdf"
            pdf.write_bytes(b"%PDF-1.4 fake")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "funnelread" / "toolchain" / "ingest" / "extract_pdf.py"),
                    str(pdf),
                    "--output",
                    str(Path(temp) / "out.md"),
                    "--report",
                    str(Path(temp) / "out.json"),
                    "--backend",
                    "docling",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertNotEqual(result.returncode, 0)
            message = result.stderr + result.stdout
            self.assertIn("docling", message)
            self.assertIn("--backend vision", message)


if __name__ == "__main__":
    unittest.main()
