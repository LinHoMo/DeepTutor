#!/usr/bin/env python3

import hashlib
import json
import re
import sys
import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))
import unittest
from pathlib import Path
from unittest.mock import patch

from core.prepare_book import (
    DependencyError,
    PreparationError,
    _parent_coverage,
    extract_epub,
    parse_txt,
    prepare_book,
)
import core.prepare_book as prepare_book_module


def importlib_find(name):
    import importlib.util

    return importlib.util.find_spec(name) is not None


class PrepareBookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_utf8_txt_chapters_and_encoding(self):
        path = self.root / "book.txt"
        path.write_text("第一章 起点\n\n这是第一段。\n\n第二章 转折\n\n这是第二段。\n", encoding="utf-8")
        result = prepare_book(path, self.root / "out", "S001")
        self.assertEqual(result["details"]["encoding"], "utf-8")
        self.assertEqual(result["statistics"]["chapter_count"], 2)
        self.assertEqual(result["status"], "complete")

    def test_gb18030_txt_decodes_without_replacement(self):
        path = self.root / "gb.txt"
        path.write_bytes("第一章 中文\n\n这是中文正文。\n".encode("gb18030"))
        result = prepare_book(path, self.root / "out-gb", "S002")
        self.assertEqual(result["details"]["encoding"], "gb18030")
        quality = json.loads((self.root / "out-gb" / "quality.json").read_text(encoding="utf-8"))
        self.assertEqual(quality["replacement_character_count"], 0)

    def test_markdown_headings_and_page_notes(self):
        path = self.root / "book.md"
        path.write_text("<!-- page: 7 -->\n# 第一章 方法\n\n正文一。\n\n## 小节\n\n正文二。\n", encoding="utf-8")
        result = prepare_book(path, self.root / "out-md", "S003")
        self.assertEqual(result["statistics"]["chapter_count"], 2)
        parents = [json.loads(line) for line in (self.root / "out-md" / "parents.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any("7" in chunk.get("pages", []) for chunk in parents))

    def test_chapter_inherits_page_in_effect(self):
        """页标记只落在换页处，紧随其后的小节必须继承当前页，否则丢页码归属。"""
        path = self.root / "inherit.md"
        path.write_text(
            "<!-- page: 12 -->\n# 第一章\n\n正文一。\n\n## 段中小节\n\n正文二。\n\n"
            "<!-- page: 13 -->\n\n## 新页小节\n\n正文三。\n",
            encoding="utf-8",
        )
        result = prepare_book(path, self.root / "out-inherit", "S004")
        quality = json.loads((self.root / "out-inherit" / "quality.json").read_text(encoding="utf-8"))
        self.assertEqual(quality["chapters_without_pages"], [])
        self.assertEqual(result["statistics"]["chapter_count"], 3)
        parents = [
            json.loads(line) for line in (self.root / "out-inherit" / "parents.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertTrue(all(chunk.get("pages") for chunk in parents))

    def test_origin_records_source_provenance(self):
        """扫描件的原始 PDF 与喂入分块的文件不同，manifest 必须记录真原件与哈希。"""
        origin = self.root / "book.pdf"
        origin.write_bytes(b"%PDF-fake-original")
        path = self.root / "book.md"
        path.write_text("# 章\n\n正文。\n", encoding="utf-8")
        result = prepare_book(
            path, self.root / "out-prov", "S005", origin=origin, source_path="sources/book.pdf", source_pages=259
        )
        digest = hashlib.sha256(origin.read_bytes()).hexdigest().upper()
        self.assertEqual(result["source_sha256"], digest)
        self.assertEqual(result["source_bytes"], len(origin.read_bytes()))
        self.assertEqual(result["source_pages"], 259)
        self.assertEqual(result["source_path"], "sources/book.pdf")

    def test_plain_text_is_its_own_source(self):
        """纯文本没有独立原件：输入文件自己就是来源，仍须可核对、可复现。"""
        path = self.root / "plain.md"
        path.write_text("# 第一章\n\n正文。\n", encoding="utf-8")
        result = prepare_book(path, self.root / "out-plain", "S006")
        digest = hashlib.sha256(path.read_bytes()).hexdigest().upper()
        manifest = json.loads((self.root / "out-plain" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(result["source_sha256"], digest)
        self.assertEqual(result["source_kind"], "input_file")
        self.assertEqual(manifest["extraction"]["backend"], "text")
        self.assertEqual(manifest["extraction"]["tool"], "markdown")
        self.assertTrue(manifest["extraction"]["note"])

    def test_long_paragraph_splits_without_losing_text(self):
        path = self.root / "long.md"
        path.write_text("# 长章\n\n" + "句子不断重复。" * 1000, encoding="utf-8")
        result = prepare_book(path, self.root / "out-long", "S004")
        parents = [json.loads(line) for line in (self.root / "out-long" / "parents.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertGreater(len(parents), 1)
        self.assertTrue(all(chunk["char_count"] <= 4500 for chunk in parents))
        quality = json.loads((self.root / "out-long" / "quality.json").read_text(encoding="utf-8"))
        self.assertTrue(quality["parent_coverage_complete"])

    def test_source_refs_are_stable_and_unique(self):
        path = self.root / "refs.txt"
        path.write_text("第一章\n\n第一段。\n\n第二段。\n", encoding="utf-8")
        prepare_book(path, self.root / "out-refs", "S005")
        content = (self.root / "out-refs" / "content.md").read_text(encoding="utf-8")
        refs = re.findall(r"<!-- (S\d{3}#C\d{3}-P\d{4}) -->", content)
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs, ["S005#C001-P0001", "S005#C001-P0002"])

    def test_parent_coverage_helper_detects_missing_text(self):
        chapters = parse_txt("第一章\n\n原文。\n")
        chunks = [{"chapter_id": "C001", "text": "不同文本", "source_refs": ["S001#C001-P0001"]}]
        self.assertFalse(_parent_coverage(chapters, chunks))

    def test_pdf_input_is_rejected_clearly(self):
        path = self.root / "book.pdf"
        path.write_bytes(b"%PDF-1.4")
        with self.assertRaises(PreparationError) as context:
            prepare_book(path, self.root / "out-pdf", "S006")
        self.assertIn("PDF 提取能力", str(context.exception))

    def test_missing_epub_dependency_is_explained(self):
        path = self.root / "book.epub"
        path.write_bytes(b"not an epub")
        with patch.dict(sys.modules, {"ebooklib": None}):
            with self.assertRaises(DependencyError) as context:
                extract_epub(path)
        self.assertIn("ebooklib", str(context.exception))

    @unittest.skipUnless(importlib_find("ebooklib") and importlib_find("bs4") and importlib_find("html2text"), "EPUB dependencies unavailable")
    def test_epub_spine_order_and_extraction(self):
        from ebooklib import epub

        book = epub.EpubBook()
        book.set_identifier("test-id")
        book.set_title("测试电子书")
        book.set_language("zh")
        first = epub.EpubHtml(title="第一章", file_name="ch1.xhtml")
        first.content = "<html><body><h1>第一章 开始</h1><p>正文第一段。</p></body></html>"
        second = epub.EpubHtml(title="第二章", file_name="ch2.xhtml")
        second.content = "<html><body><h1>第二章 结束</h1><p>正文第二段。</p></body></html>"
        book.add_item(first)
        book.add_item(second)
        book.toc = (first, second)
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        book.spine = ["nav", first, second]
        path = self.root / "sample.epub"
        epub.write_epub(str(path), book)

        result = prepare_book(path, self.root / "out-epub", "S007")
        self.assertIn("测试电子书", result["title"])
        self.assertGreaterEqual(result["statistics"]["chapter_count"], 2)
        content = (self.root / "out-epub" / "content.md").read_text(encoding="utf-8")
        self.assertLess(content.index("第一章 开始"), content.index("第二章 结束"))


class ImageTextMapTests(unittest.TestCase):
    def test_substitute_image_text_maps_basename_and_counts(self):
        from core.prepare_book import substitute_image_text

        md = "价格90![](../Images/3.png)元，反弹![](../Images/4.png)点，封面![](cover.jpg)保留"
        out, n = substitute_image_text(md, {"3.png": "⅛", "4.png": "¾"})
        self.assertEqual(n, 2)
        self.assertIn("90⅛元", out)
        self.assertIn("反弹¾点", out)
        self.assertIn("![](cover.jpg)", out)

    def test_unmapped_images_preserved(self):
        from core.prepare_book import substitute_image_text

        out, n = substitute_image_text("![](../Images/9.png)", {"3.png": "⅛"})
        self.assertEqual(n, 0)
        self.assertEqual(out, "![](../Images/9.png)")


class PageMarkerSyntaxMatrixTests(unittest.TestCase):
    """P1-1：四种页标记写法在 has_page_markers / verify_refs / lib.blocks 三处结论一致。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

    def tearDown(self):
        self.temp.cleanup()

    def test_syntax_matrix_agrees_everywhere(self):
        from core.prepare_book import has_page_markers
        from core.verify_refs import build_markers, ref_exists
        from lib import blocks

        cases = [
            ("<!-- Page 12 -->", {"12"}, "S001#p.12"),
            ("<!-- page: 12 -->", {"12"}, "S001#p.12"),
            ("<!-- pages: 12-14 -->", {"12", "13", "14"}, "S001#p.13"),
            ("<!-- 页码 12 -->", {"12"}, "S001#p.12"),
            ("<!-- p. 12 -->", {"12"}, "S001#p.12"),
        ]
        for marker, expected_pages, page_ref in cases:
            with self.subTest(marker=marker):
                text = f"<!-- S001#C001-P0001 -->\n{marker}\n正文。\n"
                path = self.root / "book.md"
                path.write_text(text, encoding="utf-8", newline="\n")
                self.assertTrue(has_page_markers(path), marker)
                paragraphs, pages, _ = build_markers(text)
                self.assertEqual(pages, expected_pages, marker)
                self.assertEqual({str(p) for p in blocks.page_marker_pages(text)}, expected_pages, marker)
                self.assertEqual({str(p) for p in blocks.parse_page_annotation(marker)}, expected_pages, marker)
                self.assertTrue(ref_exists(page_ref, (paragraphs, pages, text)), marker)

    def test_no_marker_agrees_everywhere(self):
        from core.prepare_book import has_page_markers
        from core.verify_refs import build_markers
        from lib import blocks

        text = "<!-- S001#C001-P0001 -->\n正文没有页标记。\n"
        path = self.root / "plain.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        self.assertFalse(has_page_markers(path))
        self.assertEqual(build_markers(text)[1], set())
        self.assertEqual(blocks.page_marker_pages(text), [])

    def test_range_marker_expands_into_chunk_pages(self):
        from core.prepare_book import prepare_book

        path = self.root / "range.md"
        path.write_text("<!-- pages: 12-14 -->\n# 第一章\n\n正文一。\n", encoding="utf-8", newline="\n")
        out = self.root / "out-range"
        prepare_book(path, out, "S001")
        parents = [json.loads(line) for line in (out / "parents.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(parents[0]["pages"], ["12", "13", "14"])
        quality = json.loads((out / "quality.json").read_text(encoding="utf-8"))
        self.assertEqual(quality["page_attribution"], "complete")
        self.assertEqual(quality["chapters_without_pages"], [])

    def test_bad_range_is_not_expanded(self):
        from lib import blocks

        self.assertEqual(blocks.parse_page_annotation("<!-- pages: 14-12 -->"), [])
        self.assertEqual(blocks.parse_page_annotation("<!-- pages: 1-99999 -->"), [])


class AtomicWriteTests(unittest.TestCase):
    """P2：五产物逐个原子替换，manifest 最后写；中途失败不留半截凭证。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_manifest_written_last_and_no_temp_leftovers(self):
        path = self.root / "book.md"
        path.write_text("# 第一章\n\n正文一。\n", encoding="utf-8", newline="\n")
        out = self.root / "out"
        prepare_book(path, out, "S001")
        first_manifest = (out / "manifest.json").read_bytes()
        self.assertEqual(sorted(p.name for p in out.glob("*.tmp")), [])

        path.write_text("# 第一章 改\n\n正文一。\n\n# 第二章\n\n正文二。\n", encoding="utf-8", newline="\n")
        real_writer = prepare_book_module.atomic_write_text

        def failing_writer(target, text):
            if Path(target).name == "children.jsonl":
                raise OSError("模拟写盘中途失败")
            return real_writer(target, text)

        with patch.object(prepare_book_module, "atomic_write_text", failing_writer):
            with self.assertRaises(OSError):
                prepare_book(path, out, "S001")
        self.assertEqual((out / "manifest.json").read_bytes(), first_manifest, "manifest 必须最后写，失败时仍是旧版完整凭证")
        self.assertEqual(sorted(p.name for p in out.glob("*.tmp")), [], "失败后不得留下临时文件")


if __name__ == "__main__":
    unittest.main()
