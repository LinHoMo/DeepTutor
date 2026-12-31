"""P2 三项能力测试：澄清机制、文章级批量对比、方法论出处一致性。"""

import json
import re
import tempfile
import unittest
from pathlib import Path

from funnelread.engine.clarify import Clarification, ReviewOutcome, ask, assess
from funnelread.engine.multi import MAX_SELECTED_PER_BOOK, budget_for, build_multi

REPO = Path(__file__).resolve().parents[1]

ASSET_TEXT = (
    "止损是交易的第一要义，先保住本金再谈盈利。仓位管理比预测更重要。"
    "市场永远有不确定性。耐心等待机会，不要频繁交易。"
)


class ClarificationTests(unittest.TestCase):
    def test_answerable_question_passes(self):
        result = assess("止损为什么是第一要义？", ASSET_TEXT)
        self.assertFalse(result.needs_clarification, result.reason)

    def test_empty_question_needs_clarification(self):
        self.assertTrue(assess("", ASSET_TEXT).needs_clarification)
        self.assertTrue(assess("   ", ASSET_TEXT).needs_clarification)

    def test_too_short_needs_clarification(self):
        self.assertTrue(assess("止损", ASSET_TEXT).needs_clarification)

    def test_anaphora_without_referent_needs_clarification(self):
        for question in ("它说得对吗？", "这个观点怎么样？", "那件事成立吗？"):
            result = assess(question, ASSET_TEXT)
            self.assertTrue(result.needs_clarification, question)
            self.assertIn("指代", result.reason)

    def test_out_of_scope_detected(self):
        result = assess("这本书讲量子色动力学吗？", ASSET_TEXT)
        self.assertTrue(result.needs_clarification)
        self.assertIn("覆盖率", result.reason)

    def test_clarification_offers_suggestions(self):
        result = assess("它说得对吗？", ASSET_TEXT)
        self.assertTrue(result.suggestions, "必须给出可操作的澄清建议")

    def test_offline_ask_cites_matched_argument_and_declines_unmatched_number(self):
        from funnelread.engine.clarify import ask
        from funnelread.readers import DeterministicReader

        asset = json.dumps({"core_arguments": [{
            "argument_id": "S900-A01", "argument": "测试样本包含 20 条记录。",
            "source_refs": ["S900#C001-P0001"],
        }]}, ensure_ascii=False)
        result = ask(DeterministicReader(), "测试样本包含多少条记录？", asset)
        self.assertEqual(result.used_arguments, ["S900-A01"])
        self.assertIn("S900#C001-P0001", result.answer)
        mismatch = ask(DeterministicReader(), "测试样本包含 50 条记录吗？", asset)
        self.assertFalse(mismatch.usable)
        self.assertFalse(mismatch.used_arguments)

    def test_ask_does_not_call_answerer_when_clarifying(self):
        """模糊问题不得调用执行体——那会产生假信号。"""
        calls = []

        class Spy:
            def answer_question(self, question, text):
                calls.append(question)
                return {"answer": "x"}

        outcome = ask(Spy(), "它说得对吗？", ASSET_TEXT)
        self.assertEqual(calls, [], "需要澄清时不应调用执行体")
        self.assertFalse(outcome.usable)
        self.assertTrue(outcome.clarification.needs_clarification)

    def test_ask_calls_answerer_when_clear(self):
        class Echo:
            def answer_question(self, question, text):
                return {"answer": "止损优先", "used_arguments": ["S900-A01"],
                        "can_answer_from_toc": False}

        outcome = ask(Echo(), "止损为什么是第一要义？", ASSET_TEXT)
        self.assertTrue(outcome.usable)
        self.assertEqual(outcome.answer, "止损优先")
        self.assertEqual(outcome.used_arguments, ["S900-A01"])

    def test_outcome_serializes(self):
        outcome = ask(type("N", (), {"answer_question": lambda s, q, t: {}})(),
                      "它说得对吗？", ASSET_TEXT)
        data = outcome.to_dict()
        self.assertIn("usable", data)
        self.assertFalse(data["usable"])
        self.assertTrue(data["clarification"]["needs_clarification"])


def _asset(sid, n_arguments):
    return {
        "metadata": {"title": sid, "source_ids": [sid], "extraction_status": "complete",
                     "reading_contract": {"scope": "full"}},
        "core_topic": {"question": "", "conclusion": "", "source_refs": []},
        "core_arguments": [
            {"argument_id": f"{sid}-A{i:02d}",
             "argument": f"{sid} 的第 {i} 条独特观点内容，主题各不相同。",
             "source_refs": [f"{sid}#C001-P{i:04d}"],
             "evidence": [{"claim": f"{sid} 的第 {i} 条独特观点内容，主题各不相同。",
                           "source_refs": [f"{sid}#C001-P{i:04d}"]}]}
            for i in range(1, n_arguments + 1)
        ],
    }


class ArticleLevelBatchTests(unittest.TestCase):
    def test_budget_shrinks_as_sources_grow(self):
        self.assertEqual(budget_for(2), MAX_SELECTED_PER_BOOK)
        self.assertGreater(budget_for(2), budget_for(4))
        self.assertGreaterEqual(budget_for(4), budget_for(10))
        self.assertLessEqual(budget_for(20), 3)

    def test_total_arguments_bounded_for_many_sources(self):
        """10 篇文章不应产出上百条论点——对比会失去焦点。"""
        assets = {f"S{i:03d}": _asset(f"S{i:03d}", 12) for i in range(1, 11)}
        merged = build_multi(assets)
        self.assertEqual(len(merged["documents"]), 10)
        total = sum(len(d["core_arguments"]) for d in merged["documents"])
        self.assertLessEqual(total, 60, f"总计 {total} 条，超出预算")
        self.assertGreaterEqual(total, 10, "每源至少选 1 条")

    def test_two_sources_still_selects_richly(self):
        assets = {"S001": _asset("S001", 12), "S002": _asset("S002", 12)}
        merged = build_multi(assets)
        for document in merged["documents"]:
            self.assertEqual(len(document["core_arguments"]), MAX_SELECTED_PER_BOOK)

    def test_budget_recorded_in_policy(self):
        assets = {f"S{i:03d}": _asset(f"S{i:03d}", 6) for i in range(1, 6)}
        merged = build_multi(assets)
        policy = merged["metadata"]["selection"]["policy"]
        self.assertIn("5 个来源", policy)

    def test_requires_two_sources(self):
        from funnelread.engine.multi import MergeError

        with self.assertRaises(MergeError):
            build_multi({"S001": _asset("S001", 3)})


class MethodologyDocTests(unittest.TestCase):
    """方法论文档必须与真实 schema 一致，不得引用不存在的枚举。"""

    def setUp(self):
        path = REPO / "METHODOLOGY.md"
        if not path.exists():
            self.skipTest("METHODOLOGY.md missing")
        self.text = path.read_text(encoding="utf-8")

    def test_limitation_types_match_schema(self):
        schema = json.loads((REPO / "references" / "output-schema.json").read_text(encoding="utf-8"))
        for value in schema["enums"]["limitation_type"]:
            self.assertIn(value, self.text,
                          f"方法论文档未提及真实枚举 {value}")

    def test_does_not_claim_adler_terms_as_our_field_values(self):
        """不得把艾德勒的术语写成我们的枚举值。"""
        offenders = [term for term in ("uninformed", "misinformed", "illogical", "incomplete")
                     if re.search(rf"`{term}`", self.text)]
        self.assertEqual(offenders, [],
                         f"这些是艾德勒术语，不是我们的枚举: {offenders}")

    def test_cites_adler_source(self):
        self.assertIn("Adler", self.text)
        self.assertTrue("adler-prompts" in self.text or "How_to_Read_a_Book" in self.text)

    def test_declares_deviations(self):
        self.assertIn("偏离", self.text, "必须明确写出与艾德勒的偏离之处")

    def test_linked_from_readme(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("METHODOLOGY.md", readme)


if __name__ == "__main__":
    unittest.main()