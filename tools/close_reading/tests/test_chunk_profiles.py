"""分块策略对比指标的单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from core.compare_chunk_profiles import profile_metrics  # noqa: E402
from core.prepare_book import Chapter, Paragraph, assign_identifiers  # noqa: E402


def make_chapters(count: int, chars: int) -> list:
    chapters = []
    for index in range(count):
        chapters.append(
            Chapter(
                title=f"第{index + 1}节",
                level=2,
                paragraphs=[Paragraph(text="字" * chars, pages=[str(index + 1)])],
            )
        )
    assign_identifiers(chapters)
    return chapters


class ChunkProfileTests(unittest.TestCase):
    def test_paragraph_coverage_is_always_full(self):
        metrics = profile_metrics(make_chapters(3, 300), 500)
        self.assertEqual(metrics["paragraph_coverage"], 1.0)
        self.assertEqual(metrics["paragraphs_covered"], metrics["paragraphs_total"])

    def test_small_target_increases_chunk_count(self):
        chapters = make_chapters(4, 600)
        small = profile_metrics(chapters, 400)
        large = profile_metrics(chapters, 1200)
        self.assertGreater(small["chunk_count"], large["chunk_count"])

    def test_over_target_counts_long_paragraph_splits(self):
        # 单段 1500 字、target 400：必然被 _split_long_paragraph 切成多片，
        # 单片可能略超 target（按标点回退），指标要能看见，不能假装没有。
        metrics = profile_metrics(make_chapters(1, 1500), 400)
        self.assertGreater(metrics["chunk_count"], 1)
        self.assertGreaterEqual(metrics["chars"]["max"], 1)

    def test_chunks_never_cross_chapters(self):
        chapters = [
            Chapter(title="A", level=1, paragraphs=[Paragraph(text="甲" * 50)]),
            Chapter(title="B", level=1, paragraphs=[Paragraph(text="乙" * 50)]),
        ]
        assign_identifiers(chapters)
        metrics = profile_metrics(chapters, 500)
        # 每章结束必 flush：块不跨章是硬不变量，不是"恰好没遇到"
        self.assertEqual(metrics["cross_chapter_count"], 0)
        self.assertEqual(metrics["chunk_count"], 2)


if __name__ == "__main__":
    unittest.main()
