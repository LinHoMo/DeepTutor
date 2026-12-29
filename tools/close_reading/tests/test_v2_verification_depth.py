"""验证深度：多书「零新增」检查 + 三态证据处置。

这两项来自竞争分析（COMPETITIVE.md）的 P0 结论：
- 多文档摘要幻觉率显著高于单文档，而我们的 merge-books 正处在这个高危区；
- 锚点选错但内容存在是高频错误，需要 re-attribution 自动修复而非人工翻。
"""

import json
import tempfile
import unittest
from pathlib import Path

from funnelread.core.refs import AnchorIndex
from funnelread.engine.attribution import (
    FLAGGED,
    RE_ATTRIBUTED,
    VERIFIED,
    Retriever,
    audit_asset,
    numbers_match,
    overlap,
)
from funnelread.engine.multi_audit import check_multi
from funnelread.engine.multi import build_multi
from funnelread.projects.personal import create_project

REPO = Path(__file__).resolve().parents[1]


def _asset(sid, arguments):
    return {
        "metadata": {"title": sid, "source_ids": [sid], "extraction_status": "complete",
                     "reading_contract": {"scope": "full"}},
        "core_topic": {"question": "", "conclusion": "", "source_refs": []},
        "core_arguments": arguments,
    }


class MultiZeroAdditionTests(unittest.TestCase):
    """多书整合必须零新增——论点逐字来自单书。"""

    def _single(self, sid, text, ref):
        return _asset(sid, [{"argument_id": f"{sid}-A01", "argument": text,
                             "source_refs": [ref],
                             "evidence": [{"claim": text, "source_refs": [ref]}]}])

    def test_verbatim_arguments_pass(self):
        text = "止损是交易的第一要义。"
        singles = {
            "S001": self._single("S001", text, "S001#C001-P0001"),
            "S002": self._single("S002", "完全不同的另一句话内容在这里。", "S002#C001-P0001"),
        }
        multi = build_multi(singles)
        report = check_multi(multi, singles)
        self.assertTrue(report.ok, [v.to_dict() for v in report.fabricated()])
        self.assertGreater(report.counts()["verbatim"], 0)

    def test_fabricated_argument_is_caught(self):
        text = "止损是交易的第一要义。"
        singles = {
            "S001": self._single("S001", text, "S001#C001-P0001"),
            "S002": self._single("S002", "完全不同的另一句话内容在这里。", "S002#C001-P0001"),
        }
        multi = build_multi(singles)
        # 人为注入一条书里没有的论点（模拟模型编造）
        multi["documents"][0]["core_arguments"].append({
            "argument_id": "S001-A99",
            "argument": "作者说应该在亏损时加倍下注以摊薄成本。",
            "source_refs": ["S001#C001-P0001"],
            "evidence": [],
        })
        report = check_multi(multi, singles)
        self.assertFalse(report.ok, "编造论点必须被拦下")
        fabricated = report.fabricated()
        self.assertEqual(len(fabricated), 1)
        self.assertIn("加倍下注", fabricated[0].text)

    def test_derived_from_fragments_is_allowed(self):
        """由原文片段拼接而成（非逐字）算 derived，不算编造。"""
        singles = {
            "S001": self._single("S001", "止损是交易的第一要义，先保住本金再谈盈利。",
                                 "S001#C001-P0001"),
            "S002": self._single("S002", "另一本书的观点在这里表达。", "S002#C001-P0001"),
        }
        multi = build_multi(singles)
        multi["documents"][0]["core_arguments"].append({
            "argument_id": "S001-A98",
            "argument": "止损是交易的第一要义，先保住本金。",
            "source_refs": ["S001#C001-P0001"],
            "evidence": [],
        })
        report = check_multi(multi, singles)
        self.assertTrue(report.ok)
        kinds = [v.kind for v in report.verdicts if v.argument_id == "S001-A98"]
        self.assertIn(kinds[0], ("verbatim", "derived"))


class AttributionTests(unittest.TestCase):
    TEXT = (
        "<!-- S900#C001 -->\n# 章\n\n"
        "<!-- S900#C001-P0001 -->\n止损是交易的第一要义，先保住本金再谈盈利。\n\n"
        "<!-- S900#C001-P0002 -->\n市场永远有不确定性，仓位管理比预测更重要。\n\n"
        "<!-- S900#C001-P0003 -->\n耐心等待机会，不要频繁交易。\n"
    )

    def setUp(self):
        self.anchors = AnchorIndex.from_text(self.TEXT)

    def test_overlap_and_numbers(self):
        self.assertGreater(overlap("止损是交易的第一要义", "止损是交易的第一要义，先保住本金"), 0.5)
        self.assertLess(overlap("完全无关的内容", "止损是交易的第一要义"), 0.2)
        self.assertTrue(numbers_match("涨到 112 块", "涨到了112¼块"))
        self.assertFalse(numbers_match("涨到 999 块", "涨到了112¼块"))

    def test_retriever_finds_relevant_passage(self):
        retriever = Retriever(self.anchors)
        results = retriever.search("仓位管理比预测更重要", k=2)
        self.assertTrue(results)
        self.assertEqual(results[0][0], "S900#C001-P0002")

    def test_verified_when_anchor_supports(self):
        asset = {"core_arguments": [{
            "argument_id": "S900-A01", "argument": "止损是交易的第一要义",
            "source_refs": ["S900#C001-P0001"],
            "evidence": [{"claim": "止损是交易的第一要义，先保住本金再谈盈利。",
                          "source_refs": ["S900#C001-P0001"]}],
        }]}
        result = audit_asset(asset, self.anchors)
        self.assertEqual(result.counts()[VERIFIED], 1)
        self.assertTrue(result.ok)

    def test_re_attributed_when_anchor_wrong(self):
        """内容在书里、但引错了段——应自动改指，而不是标记失败。"""
        asset = {"core_arguments": [{
            "argument_id": "S900-A02", "argument": "仓位管理比预测更重要",
            "source_refs": ["S900#C001-P0001"],
            "evidence": [{"claim": "市场永远有不确定性，仓位管理比预测更重要。",
                          "source_refs": ["S900#C001-P0001"]}],
        }]}
        result = audit_asset(asset, self.anchors)
        counts = result.counts()
        self.assertEqual(counts[RE_ATTRIBUTED], 1, result.to_dict())
        moved = [d for d in result.dispositions if d.state == RE_ATTRIBUTED][0]
        self.assertEqual(moved.new_refs, ["S900#C001-P0002"])
        self.assertTrue(result.ok, "改指成功不算失败")

    def test_flagged_when_nowhere_in_book(self):
        asset = {"core_arguments": [{
            "argument_id": "S900-A03", "argument": "作者主张亏损时加倍下注",
            "source_refs": ["S900#C001-P0001"],
            "evidence": [{"claim": "作者主张亏损时应该加倍下注摊薄成本。",
                          "source_refs": ["S900#C001-P0001"]}],
        }]}
        result = audit_asset(asset, self.anchors)
        self.assertEqual(result.counts()[FLAGGED], 1)
        self.assertFalse(result.ok, "书里找不到支持必须阻断")

    def test_number_mismatch_forces_flag(self):
        """数字对不上时，即使字面相似也不能算确认。"""
        asset = {"core_arguments": [{
            "argument_id": "S900-A04", "argument": "涨到 999 块",
            "source_refs": ["S900#C001-P0001"],
            "evidence": [{"claim": "涨到 999 块然后卖出。",
                          "source_refs": ["S900#C001-P0001"]}],
        }]}
        result = audit_asset(asset, self.anchors)
        self.assertNotEqual(result.dispositions[0].state, VERIFIED)

    def test_empty_claim_is_flagged_not_crash(self):
        asset = {"core_arguments": [{
            "argument_id": "S900-A05", "argument": "",
            "source_refs": [], "evidence": [{"claim": "", "source_refs": []}],
        }]}
        result = audit_asset(asset, self.anchors)
        self.assertEqual(result.counts()[FLAGGED], 1)


@unittest.skipUnless((REPO / "project" / "classics" / "single").exists(),
                     "real book data not present (gitignored)")
class RealBookAuditTests(unittest.TestCase):
    def test_classics_evidence_all_verified(self):
        from funnelread.projects import load_project

        proj = load_project(REPO / "project" / "classics")
        asset = json.loads(proj.asset_path("S003").read_text(encoding="utf-8"))
        anchors = AnchorIndex.from_extract_dir(proj.extracted_dir("S003"))
        result = audit_asset(asset, anchors)
        self.assertTrue(result.ok, [d.to_dict() for d in result.flagged()])
        self.assertGreater(result.counts()[VERIFIED], 10)

    def test_investing_multi_has_zero_fabrication(self):
        from funnelread.engine.multi_audit import check_project
        from funnelread.projects import load_project

        proj = load_project(REPO / "project" / "investing")
        report = check_project(proj)
        self.assertTrue(report.ok, [v.to_dict() for v in report.fabricated()])
        self.assertEqual(report.counts()["fabricated"], 0)


if __name__ == "__main__":
    unittest.main()
