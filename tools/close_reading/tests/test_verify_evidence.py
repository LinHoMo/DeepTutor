#!/usr/bin/env python3
"""verify_evidence 的段落解析必须把正文如实挂回对应的段标记。"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from core.verify_evidence import (
    build_idf,
    check_numbers,
    load_paragraphs,
    possible_contradiction,
    resolve_text,
    tokenize,
    weighted_overlap,
)


CONTENT = """<!-- S001#C001 -->
<!-- pages: 3 -->
## 第一章 标题
<!-- S001#C001-P0001 -->
<!-- pages: 3 -->
第一段正文，讲的是风险。

<!-- S001#C002 -->
<!-- pages: 4 -->
## 第二章 另一个标题
<!-- S001#C002-P0001 -->
<!-- pages: 4 -->
第二段正文，讲的是耐心。
"""


class VerifyEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "content.md"
        self.path.write_text(CONTENT, encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_paragraph_text_is_not_overwritten_by_next_chapter_heading(self):
        paragraphs, _ = load_paragraphs(self.path)
        self.assertEqual(paragraphs["S001#C001-P0001"], "第一段正文，讲的是风险。")
        self.assertEqual(paragraphs["S001#C002-P0001"], "第二段正文，讲的是耐心。")

    def test_headings_are_not_mistaken_for_paragraph_text(self):
        paragraphs, _ = load_paragraphs(self.path)
        for text in paragraphs.values():
            self.assertNotIn("标题", text)

    def test_pages_marker_does_not_drop_following_paragraph(self):
        paragraphs, by_page = load_paragraphs(self.path)
        self.assertEqual(len(paragraphs), 2)
        self.assertIn("第一段正文，讲的是风险。", by_page.get("3", []))
        self.assertIn("第二段正文，讲的是耐心。", by_page.get("4", []))

    def test_page_reference_resolves_through_page_index(self):
        paragraphs, by_page = load_paragraphs(self.path)
        text, kind = resolve_text("S001#p.4", paragraphs, by_page)
        self.assertEqual(kind, "page")
        self.assertIn("耐心", text)

    def test_overlap_detects_shared_bigrams(self):
        tokens = tokenize("讲的是风险和耐心")
        self.assertIn("2:风险", tokens)
        self.assertIn("2:耐心", tokens)

    def test_common_terms_weigh_less_than_rare_terms(self):
        paragraphs = {f"p{i}": "股市 投资 的 道理" for i in range(20)}
        paragraphs["rare"] = "社保基金 入市 养老金"
        idf = build_idf(paragraphs)
        self.assertLess(idf["2:股市"], idf["2:社保"])

    def test_idf_weighting_rewards_rare_overlap(self):
        paragraphs = {f"p{i}": "股市 投资" for i in range(20)}
        paragraphs["target"] = "养老金入市"
        idf = build_idf(paragraphs)
        claim = tokenize("养老金入市")
        source = tokenize("股市投资很多年，养老金入市")
        self.assertGreaterEqual(weighted_overlap(claim, source, idf), 0.9)

    def test_number_missing_from_source_is_reported(self):
        missing = check_numbers("2440 点有望成为底部", "股市在 2240 点获得支撑")
        self.assertEqual(missing[1], ["2440"])

    def test_number_with_spaces_still_matches(self):
        self.assertEqual(check_numbers("跌到 4 元", "一直到了4 元，赔得血本无归")[1], [])
        self.assertEqual(check_numbers("上证 50PE 只有 8.3", "上证 50PE 只有8.3，股息收益率")[1], [])

    def test_positive_claim_against_negated_predicate_is_flagged(self):
        """负例 N03 的形态：引述说"应当用高杠杆"，原文说"远离杠杆"。"""
        claim = "普通投资者应当使用高杠杆来获取超额收益。"
        source = "我认为，普通人要远离杠杆。"
        flagged, sentence = possible_contradiction(claim, source)
        self.assertTrue(flagged)
        self.assertIn("远离杠杆", sentence)

    def test_claim_with_its_own_negation_is_not_flagged(self):
        claim = "作者反对普通投资者使用高杠杆。"
        source = "我认为，普通人要远离杠杆。"
        self.assertFalse(possible_contradiction(claim, source)[0])

    def test_emphasis_phrase_is_not_treated_as_negation(self):
        claim = "作者认为社保基金入市是不可忽视的信号。"
        source = "我多次强调，不可忽视社保基金入市这个信号。"
        self.assertFalse(possible_contradiction(claim, source)[0])

    def test_verbatim_quote_is_never_a_contradiction(self):
        """逐字引用不可能与原文矛盾：C014 的"价格还不能抬得太高"曾被自己的否定词判成矛盾。"""
        sentence = "我必须进行一场战略撤退，回补一千万包玉米，价格还不能抬得太高。"
        self.assertFalse(possible_contradiction(sentence, sentence)[0])
        self.assertFalse(possible_contradiction(sentence, "他说：" + sentence)[0])

    def test_plain_description_has_no_polarity_to_flip(self):
        claim = "作者把投资品种按风险与杠杆率分为五档。"
        source = "我认为能把自己的财富管理好就不错了，切记要远离杠杆。"
        self.assertFalse(possible_contradiction(claim, source)[0])


if __name__ == "__main__":
    unittest.main()
