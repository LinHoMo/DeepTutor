"""提取层重建的锚点保真回归。

锁死一个真实缺陷：按标题重新推导章节会丢章（S002 有 151 章标记、其中 143 章有正文，
重新推导只得 143 章却把无独立标题行的章合并掉），并让段落编号与既有资产引用错位。
重建必须逐字沿用 content.md 的权威标记。
"""

import json
import re
import tempfile
import unittest
from pathlib import Path

from funnelread.core.prepare import from_markers, parse_text, write_extracted
from funnelread.core.refs import AnchorIndex
from funnelread.engine.session import ReadingSession
from funnelread.projects.personal import create_project
from funnelread.readers import DeterministicReader

REPO = Path(__file__).resolve().parents[1]
REAL = [
    (REPO / "project" / "investing", "S001"),
    (REPO / "project" / "investing", "S002"),
    (REPO / "project" / "classics", "S003"),
]


class TestMarkerFidelity(unittest.TestCase):
    def test_chapter_without_heading_line_is_not_lost(self):
        """章标记存在但没有独立标题行时，该章不得被合并或丢弃。"""
        content = (
            "<!-- S900#C001 -->\n# 有标题的章\n\n"
            "<!-- S900#C001-P0001 -->\n第一段。\n\n"
            "<!-- S900#C002 -->\n"
            "<!-- S900#C002-P0001 -->\n没有标题行的章。\n\n"
            "<!-- S900#C003 -->\n# 第三章\n\n"
            "<!-- S900#C003-P0001 -->\n第三段。\n"
        )
        book = from_markers(content, "S900", "书")
        self.assertEqual([c.chapter_id for c in book.chapters], ["C001", "C002", "C003"])
        refs = {r for _cid, paras in book.chapter_texts().items() for r, _t in paras}
        self.assertEqual(refs, {"S900#C001-P0001", "S900#C002-P0001", "S900#C003-P0001"})

    def test_paragraph_numbers_are_not_renumbered(self):
        """段落编号沿用标记，即使不连续也不重排。"""
        content = (
            "<!-- S900#C001 -->\n# 章\n\n"
            "<!-- S900#C001-P0003 -->\n第三段。\n\n"
            "<!-- S900#C001-P0007 -->\n第七段。\n"
        )
        book = from_markers(content, "S900", "书")
        refs = [r for _cid, paras in book.chapter_texts().items() for r, _t in paras]
        self.assertEqual(refs, ["S900#C001-P0003", "S900#C001-P0007"])

    def test_page_annotations_are_not_body(self):
        content = (
            "<!-- S900#C001 -->\n# 章\n\n"
            "<!-- pages: 12 -->\n"
            "<!-- S900#C001-P0001 -->\n正文。\n"
        )
        book = from_markers(content, "S900", "书")
        self.assertEqual(book.chapters[0].paragraphs[0].text, "正文。")

    def test_roundtrip_write_then_rebuild_is_exact(self):
        book = parse_text("# 甲\n\n一。\n\n二。\n\n# 乙\n\n三。\n", "书", "S900")
        with tempfile.TemporaryDirectory() as tmp:
            out = write_extracted(book, Path(tmp) / "x")
            rebuilt = from_markers((out / "content.md").read_text(encoding="utf-8"), "S900", "书")
            self.assertEqual(book.chapter_texts(), rebuilt.chapter_texts())


@unittest.skipUnless(all((root / "extracted").exists() for root, _sid in REAL),
                     "real book data not present (gitignored)")
class TestRealBookAnchorFidelity(unittest.TestCase):
    def test_every_real_book_anchor_matches_markers_exactly(self):
        from funnelread.projects.personal import load_project

        for root, sid in REAL:
            with self.subTest(source=sid):
                proj = load_project(root)
                session = ReadingSession(proj, DeterministicReader(), sid)
                book = session.load_prepared()
                extract = proj.extracted_dir(sid)
                content = (extract / "content.md").read_text(encoding="utf-8")
                marks = set(re.findall(r"<!--\s*(S\d{3}#C\d{3}-P\d{4})\s*-->", content))
                rebuilt = {r for _cid, paras in book.chapter_texts().items() for r, _t in paras}
                self.assertEqual(rebuilt, marks, f"{sid} 锚点与权威标记不一致")
                # 重建的章数 = 有正文章节数（空章不计），与阅读契约语义一致
                manifest = json.loads((extract / "manifest.json").read_text(encoding="utf-8"))
                self.assertLessEqual(len(book.chapters), manifest["statistics"]["chapter_count"])
                index = AnchorIndex.from_extract_dir(extract)
                for ref in rebuilt:
                    self.assertTrue(index.exists(ref), ref)


if __name__ == "__main__":
    unittest.main()
