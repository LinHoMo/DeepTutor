"""section_path（标题层级路径）的单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from lib.sections import as_text, iter_sections, path_by_chapter  # noqa: E402
from core.prepare_book import (  # noqa: E402
    Chapter,
    Paragraph,
    assign_identifiers,
    chunk_chapters,
    readable_epub_title,
)

SAMPLE = """<!-- S001#C001 -->
<!-- pages: 1 -->
# 第一部

<!-- S001#C002 -->
<!-- pages: 2 -->
## 第一章

<!-- S001#C003 -->
<!-- pages: 3 -->
#### 小标题

<!-- S001#C004 -->
<!-- pages: 4 -->
## 第二章

<!-- S001#C005 -->
<!-- pages: 5 -->
### 第一节
"""


class EpubTitleTests(unittest.TestCase):
    def test_internal_filename_is_not_a_chapter_title(self):
        self.assertEqual(readable_epub_title("Text/cover.xhtml", has_chapters=False), "封面")
        self.assertEqual(readable_epub_title("Text/chapter1.xhtml", has_chapters=True), "未命名章节")

    def test_readable_name_is_kept(self):
        self.assertEqual(readable_epub_title("版权信息", has_chapters=True), "版权信息")


class SectionPathTests(unittest.TestCase):
    def test_level_chain_and_skip(self):
        sections = iter_sections(SAMPLE)
        paths = {item["chapter_id"]: item["path"] for item in sections}
        self.assertEqual(paths["C001"], ["第一部"])
        self.assertEqual(paths["C002"], ["第一部", "第一章"])
        # ## 直接跳到 ####：按最近的小级别祖先继承，不断链
        self.assertEqual(paths["C003"], ["第一部", "第一章", "小标题"])
        # 同级标题要回退，不能把上一章留在链里
        self.assertEqual(paths["C004"], ["第一部", "第二章"])
        self.assertEqual(paths["C005"], ["第一部", "第二章", "第一节"])

    def test_path_by_chapter_and_text(self):
        paths = path_by_chapter(SAMPLE)
        self.assertEqual(as_text(paths["C005"]), "第一部 > 第二章 > 第一节")

    def test_chunk_carries_section_path(self):
        chapters = [
            Chapter(title="第一部", level=1),
            Chapter(title="第一章", level=2, paragraphs=[Paragraph(text="正文一段", pages=["2"])]),
        ]
        assign_identifiers(chapters)
        chunks = chunk_chapters(chapters, "S001", 100, "PA")
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertIn("section_path", chunk)
            self.assertEqual(chunk["section_path"][-1], chunk["chapter_title"])
            self.assertEqual(chunk["section_path_text"], " > ".join(chunk["section_path"]))


if __name__ == "__main__":
    unittest.main()
