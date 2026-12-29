"""前置层重建与视觉覆盖率的单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from ingest.split_frontmatter import compare_pages, parse_pages, render, split_pages  # noqa: E402
from ingest.visual_coverage import summarize  # noqa: E402

RAW = """prelude
<!-- Page 1 -->

封面 A

<!-- Page 2 -->

正文 B

<!-- Page 3 -->

正文 C
"""


class SplitFrontmatterTests(unittest.TestCase):
    def test_parse_pages_expands_range_and_commas(self):
        self.assertEqual(parse_pages("1-3,5"), [1, 2, 3, 5])

    def test_split_pages_keys_on_markers_only(self):
        blocks = split_pages(RAW)
        self.assertEqual(sorted(blocks), [1, 2, 3])
        self.assertNotIn("prelude", blocks[1])
        self.assertIn("封面 A", blocks[1])

    def test_render_keeps_one_marker_per_page(self):
        text = render(split_pages(RAW), [1, 2])
        self.assertEqual(text.count("<!-- Page"), 2)
        self.assertIn("正文 B", text)
        self.assertNotIn("正文 C", text)

    def test_compare_pages_reports_normalized_difference(self):
        blocks = split_pages(RAW)
        current = {"1": "封面  A", "2": "正文 B", "3": "正文 D"}
        self.assertEqual(compare_pages(blocks, current, [1, 2, 3]), [3])


class VisualCoverageTests(unittest.TestCase):
    def setUp(self):
        self.queue = {
            "source_ids": ["S002"],
            "included": [
                {"page": 5, "priority": "高", "status": "pending"},
                {"page": 9, "priority": "中", "status": "pending"},
            ],
        }
        self.record = {
            "rendered_pages": [5, 6],
            "observations": [{"page": 5, "status": "confirmed_with_correction"}],
        }

    def test_queue_status_follows_observation_record(self):
        report = summarize(self.queue, self.record, 10)
        pages = {item["page"]: item["status"] for item in report["queue"]["included"]}
        self.assertEqual(pages[5], "reviewed")
        self.assertEqual(pages[9], "pending")

    def test_partial_coverage_is_stated_not_hidden(self):
        report = summarize(self.queue, self.record, 10)
        self.assertEqual(report["state"], "partial")
        self.assertEqual(report["pages_reviewed"], 1)
        self.assertIn("部分覆盖", report["note"])

    def test_high_priority_pending_is_counted(self):
        queue = {"included": [{"page": 7, "priority": "高", "status": "pending"}]}
        report = summarize(queue, {"rendered_pages": [], "observations": []}, 10)
        self.assertEqual(report["pending_high"], [7])


if __name__ == "__main__":
    unittest.main()
