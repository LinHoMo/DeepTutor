#!/usr/bin/env python3
"""Tests for OCR Markdown cleanup."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))
import unittest

from ingest.clean_ocr_markdown import clean_ocr_markdown, normalize_heading


class CleanOcrMarkdownTests(unittest.TestCase):
    def test_drops_front_matter_and_preserves_page_annotations(self):
        text = """<!-- Page 1 -->

cover noise

<!-- Page 23 -->

body line one
body line two
"""
        result = clean_ocr_markdown(text, set(), 23, 5)
        self.assertNotIn("cover noise", result)
        self.assertIn("<!-- Page 23 -->", result)
        self.assertIn("body line one", result)

    def test_removes_repeated_running_header(self):
        pages = []
        for page in range(10, 20):
            pages.append(
                f"<!-- Page {page} -->\n\nThe Book Title (3rd edition)\n\nContent for page {page} with enough characters to stay as body text."
            )
        result = clean_ocr_markdown("\n\n".join(pages), set(), None, 3)
        self.assertNotIn("The Book Title (3rd edition)", result)
        self.assertGreaterEqual(result.count("Content for page"), 10)

    def test_promotes_known_heading(self):
        text = """<!-- Page 5 -->

章节标题一

这一段是正文内容，长度足够长，因此会留在标题下面作为普通段落。
"""
        result = clean_ocr_markdown(text, {normalize_heading("章节标题一")}, None, 5)
        self.assertIn("## 章节标题一", result)

    def test_promotes_short_candidate_heading(self):
        text = """<!-- Page 5 -->

投资品种的选择

投资品种的选择有很多，有高风险的，也有低风险的，需要根据自己的承受能力判断。
"""
        result = clean_ocr_markdown(text, set(), None, 5)
        self.assertIn("### 投资品种的选择", result)

    def test_does_not_promote_long_wrapped_paragraph_line(self):
        line = "投资者需要首先判断自己的风险承受能力然后再考虑投入资金的规模与后续安排"
        text = f"""<!-- Page 5 -->

{line}

这一段是正文内容，长度足够长，因此会留在标题下面作为普通段落。
"""
        result = clean_ocr_markdown(text, set(), None, 5)
        self.assertNotIn(f"### {line}", result)
        self.assertIn(line, result)

    def test_part_header_with_embedded_body_is_not_promoted(self):
        line = (
            "第五部分 我眼中的大势 所以任何一个国家也不敢贸然印发太多的钞票，"
            "但股票的数量是无限的，它没有控制通货膨胀的义务。"
        )
        text = f"""<!-- Page 5 -->

{line}

后续正文继续说明这个判断。
"""
        result = clean_ocr_markdown(text, set(), None, 5)
        self.assertNotIn(f"# {line}", result)

    def test_keeps_first_part_header_once(self):
        text = """<!-- Page 5 -->

第一部分 有的人冲动有的人沉稳

正文段落，长度足够长，保持为普通段落不会被提升为标题。

<!-- Page 6 -->

第一部分 有的人冲动有的人沉稳

下一页正文段落，长度足够长，保持为普通段落不会被提升为标题。
"""
        result = clean_ocr_markdown(text, set(), None, 5)
        self.assertEqual(result.count("# 第一部分"), 1)
        self.assertNotIn("### 第一部分", result)


if __name__ == "__main__":
    unittest.main()
