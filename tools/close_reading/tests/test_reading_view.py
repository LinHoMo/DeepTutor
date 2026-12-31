"""人类阅读视图的清洗与拆分契约。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from lib.reading_view import (  # noqa: E402
    boundary_view,
    evidence_view,
    join_values,
    key_points,
    prose,
    short_label,
)


class ReadingViewTests(unittest.TestCase):
    def test_boundary_labels_counter_evidence_as_quote(self):
        """有反证时必须标明它是「反证引文」，不能被读成论点自身的边界。"""
        argument = {"counter_evidence": [{"claim": "作者也承认时机过早仍会亏损。", "reason": "时机限定"}]}
        text = boundary_view(argument)
        self.assertTrue(text.startswith("反证引文"))
        self.assertIn("作者也承认时机过早仍会亏损。", text)
        self.assertIn("时机限定", text)

    def test_boundary_without_counter_evidence_keeps_silence_warning(self):
        self.assertEqual(
            boundary_view({"counter_evidence": []}),
            "原文未登记明确反例；不要把沉默当成支持。",
        )

    def test_prose_strips_ocr_markers_and_balances_quotes(self):
        self.assertEqual(prose("态度不同[63]是唯一区别"), "态度不同是唯一区别")
        self.assertEqual(prose("他说：“知道该做什么"), "他说：“知道该做什么”")
        self.assertEqual(prose("[40]不要相信专家"), "不要相信专家")
        self.assertEqual(prose("[1]Grammer school"), "Grammer school")
        self.assertEqual(prose("在[29]之后"), "在之后")

    def test_prose_normalizes_paired_ascii_quotes_in_chinese(self):
        self.assertEqual(prose("在常人希望时恐惧，恐惧时希望"), "在常人希望时恐惧，恐惧时希望")
        self.assertEqual(prose("把'不该做什么'写成清单"), "把“不该做什么”写成清单")

    def test_join_values_never_leaks_python_repr(self):
        self.assertEqual(join_values(["甲", "乙"]), "甲；乙")
        self.assertEqual(join_values("甲"), "甲")
        self.assertNotIn("[", join_values(["甲"]))

    def test_short_label_never_emits_ellipsis(self):
        label = short_label("把情绪信号记成反向指标：最想加仓和解套的时刻往往最危险。", limit=22)
        self.assertNotIn("…", label)
        self.assertLessEqual(len(label), 22)

    def test_key_points_prefer_display_override(self):
        argument = {
            "argument": "第一句。第二句。第三句。",
            "display": {"key_points": ["甲", "乙"]},
        }
        self.assertEqual(key_points(argument), ["甲", "乙"])

    def test_key_points_keep_sentences_whole(self):
        argument = {
            "argument": "投机的第一要义是知道不该做什么：进场不是捡钱，经验必须真金白银去买，成长就是试错，每条规则都是学费换来的；因此赔钱学来的经验更安全。小本推演替代不了实盘验证。"
        }
        points = key_points(argument)
        self.assertGreaterEqual(len(points), 2)
        self.assertTrue(all(not point.endswith(("，", "、", "；")) for point in points))
        self.assertTrue(all("…" not in point for point in points))

    def test_key_points_never_emits_clause_fragments(self):
        """长句不再按逗号切成 `- 是不可越过的红线。` 这类碎片。"""
        long_sentence = "杠杆是不可越过的红线，" + "任何一次失误都可能吞掉全部本金，" * 4 + "因此先算清能亏多少。"
        argument = {"argument": long_sentence + "第二条主张是不要预测点位。"}
        points = key_points(argument)
        self.assertEqual(points, [long_sentence, "第二条主张是不要预测点位。"])
        self.assertTrue(all(point.endswith(("。", "！", "？", "…")) for point in points))

    def test_key_points_truncate_only_overlong_sentences(self):
        overlong = "先算清能亏多少，" * 30 + "最后才谈能赚多少。"
        argument = {"argument": overlong + "短句照样保留。"}
        points = key_points(argument)
        self.assertGreater(len(overlong), 144)
        self.assertTrue(points[0].endswith("…"))
        self.assertLessEqual(len(points[0]), 144)
        self.assertEqual(points[1], "短句照样保留。")

    def test_key_points_keep_closing_quote_with_previous_sentence(self):
        argument = {"argument": "他说：“先算风险。”然后再谈收益。"}
        self.assertEqual(key_points(argument), ["他说：“先算风险。”", "然后再谈收益。"])

    def test_key_points_without_terminal_punctuation_stays_one_point(self):
        argument = {"argument": "没有句末标点的一段主张"}
        self.assertEqual(key_points(argument), ["没有句末标点的一段主张"])

    def test_evidence_keeps_all_claims_with_own_refs(self):
        argument = {
            "evidence": [
                {"claim": "证据一[29]", "source_refs": ["S001#C001-P0001"]},
                {"claim": "证据二", "source_refs": ["S001#C002-P0002"]},
            ]
        }
        view = evidence_view(argument)
        self.assertEqual(len(view), 2)
        self.assertEqual(view[0]["claim"], "证据一")
        self.assertEqual(view[1]["source_refs"], ["S001#C002-P0002"])


if __name__ == "__main__":
    unittest.main()
