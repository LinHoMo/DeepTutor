#!/usr/bin/env python3
"""页归属三态：complete / partial / none / not_applicable。

"全书页号丢失"曾经被写成"没有缺页号的章节"（空数组），门禁因此永远通过。
这些用例锁住修复后的语义。
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from core.prepare_book import Chapter, Paragraph, build_quality, has_page_markers  # noqa: E402


def chapters(pages_with: bool, pages_without: bool) -> list:
    result = []
    if pages_with:
        result.append(
            Chapter(title="有页码", paragraphs=[Paragraph(text="正文一", pages=["12"])], pages=["12"], chapter_id="C001")
        )
    if pages_without:
        result.append(
            Chapter(title="无页码", paragraphs=[Paragraph(text="正文二", pages=[])], pages=[], chapter_id="C002")
        )
    return result


class PageAttributionTests(unittest.TestCase):
    def test_all_chapters_have_pages(self):
        quality = build_quality("S001", chapters(True, False), [], paginated=True)
        self.assertEqual(quality["page_attribution"], "complete")
        self.assertEqual(quality["chapters_without_pages"], [])

    def test_some_chapters_have_pages(self):
        quality = build_quality("S001", chapters(True, True), [], paginated=True)
        self.assertEqual(quality["page_attribution"], "partial")
        self.assertEqual(quality["chapters_without_pages"], ["C002"])

    def test_no_chapters_have_pages(self):
        quality = build_quality("S001", chapters(False, True), [], paginated=True)
        self.assertEqual(quality["page_attribution"], "none")
        self.assertEqual(quality["chapters_without_pages"], ["C002"])
        self.assertEqual(quality["status"], "warning")

    def test_epub_is_not_applicable(self):
        quality = build_quality("S001", chapters(False, True), [], paginated=False)
        self.assertEqual(quality["page_attribution"], "not_applicable")


class HasPageMarkersTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_markdown_with_marker(self):
        path = self.root / "a.md"
        path.write_text("<!-- Page 12 -->\n正文\n", encoding="utf-8")
        self.assertTrue(has_page_markers(path))

    def test_markdown_without_marker(self):
        path = self.root / "b.md"
        path.write_text("正文\n", encoding="utf-8")
        self.assertFalse(has_page_markers(path))

    def test_gb18030_text_does_not_raise(self):
        path = self.root / "c.txt"
        path.write_bytes("中文正文没有页标记".encode("gb18030"))
        self.assertFalse(has_page_markers(path))

    def test_pdf_counts_as_paginated(self):
        path = self.root / "d.pdf"
        path.write_bytes(b"%PDF-1.4")
        self.assertTrue(has_page_markers(path))


if __name__ == "__main__":
    unittest.main()
