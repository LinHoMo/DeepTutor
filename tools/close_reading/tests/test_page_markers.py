#!/usr/bin/env python3
"""页标记回填：以带标记的参考层为坐标，只插入标记、不改正文。"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from ingest.restore_page_markers import insert_markers, page_at, page_boundaries, reference_page_lengths  # noqa: E402

REFERENCE = """<!-- Page 10 -->
甲甲甲甲甲甲甲甲甲甲甲甲

乙乙乙乙乙乙乙乙乙乙乙乙

<!-- Page 11 -->
丙丙丙丙丙丙丙丙丙丙丙丙

丁丁丁丁丁丁丁丁丁丁丁丁
"""

TARGET = """甲甲甲甲甲甲甲甲甲甲甲甲

乙乙乙乙乙乙乙乙乙乙乙乙

丙丙丙丙丙丙丙丙丙丙丙丙

丁丁丁丁丁丁丁丁丁丁丁丁
"""


class PageBoundaryTests(unittest.TestCase):
    def test_offsets_are_character_offsets(self):
        norm, boundaries = page_boundaries(REFERENCE)
        self.assertEqual(len(norm), 48)
        self.assertEqual(boundaries[0], (0, 10))
        self.assertEqual(boundaries[1][0], 24)

    def test_page_at(self):
        _, boundaries = page_boundaries(REFERENCE)
        self.assertEqual(page_at(0, boundaries), 10)
        self.assertEqual(page_at(23, boundaries), 10)
        self.assertEqual(page_at(24, boundaries), 11)
        self.assertEqual(page_at(47, boundaries), 11)

    def test_reference_without_markers_is_rejected(self):
        with self.assertRaises(SystemExit):
            insert_markers(TARGET, "没有页标记的参考层")

    def test_page_lengths_are_counted_per_page(self):
        lengths = reference_page_lengths(REFERENCE)
        self.assertEqual(lengths[10], 24)
        self.assertEqual(lengths[11], 24)

    def test_page_with_body_but_no_marker_is_reported(self):
        # 目标里整页缺失（第 11 页两段都删掉），报告必须点出这一页没有标记
        target = TARGET.replace("丙丙丙丙丙丙丙丙丙丙丙丙\n\n", "").replace("丁丁丁丁丁丁丁丁丁丁丁丁\n", "")
        _, report = insert_markers(target, REFERENCE)
        self.assertIn(11, report["missing_pages"])


class InsertMarkerTests(unittest.TestCase):
    def test_markers_are_inserted_at_matching_boundaries(self):
        text, report = insert_markers(TARGET, REFERENCE)
        self.assertEqual(report["markers_inserted"], 2)
        self.assertEqual(report["paragraphs"], 4)
        self.assertEqual(report["unmatched_paragraphs"], 0)
        self.assertIn("<!-- Page 10 -->", text)
        self.assertIn("<!-- Page 11 -->", text)
        # 正文一个字都不变
        self.assertEqual(
            "".join(line for line in text.split("\n") if not line.startswith("<!--")).replace("\n", ""),
            TARGET.replace("\n", ""),
        )

    def test_marker_order_follows_reference(self):
        text, _ = insert_markers(TARGET, REFERENCE)
        self.assertLess(text.index("<!-- Page 10 -->"), text.index("<!-- Page 11 -->"))

    def test_deleted_paragraph_does_not_shift_later_pages(self):
        target = TARGET.replace("乙乙乙乙乙乙乙乙乙乙乙乙\n\n", "")
        text, report = insert_markers(target, REFERENCE)
        self.assertEqual(report["markers_inserted"], 2)
        # 乙 被删掉后，丙 仍应落在第 11 页，而不是被整体前移
        self.assertLess(text.index("<!-- Page 11 -->"), text.index("丙丙丙"))

    def test_empty_target_has_no_markers(self):
        text, report = insert_markers("", REFERENCE)
        self.assertEqual(report["paragraphs"], 0)
        self.assertEqual(report["markers_inserted"], 0)


if __name__ == "__main__":
    unittest.main()
