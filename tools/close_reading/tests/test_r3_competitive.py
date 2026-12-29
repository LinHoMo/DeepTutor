#!/usr/bin/env python3
"""R3 竞争调研落地项的回归测试（负样本纪律：每个检查项都配正/负样本）。

来源：COMPETITIVE-R2.md §六。四个能力：
1. 锚点隔离区（quarantine）：verify_refs 失败的锚点留痕不静默丢（借 dsh-reading）；
2. 引用精确率（citation precision）：锚点不夹带无关段（借 LongCite/CiteEval Exclusivity）；
3. 完成度报告消费精确率（R2 报告 §六 P2 引用精确率行）；
4. 投影泄漏检测：人读字段不得含内部字段名（借 paper-reading-workflow-zh）。
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}

sys.path.insert(0, str(SCRIPTS))


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


CONTENT = """<!-- S001#C001 -->
<!-- pages: 3 -->
## 第一章
<!-- S001#C001-P0001 -->
<!-- pages: 3 -->
市场操纵与内幕叙事只能作为历史案例。
"""

PARA = {
    "chapter_id": "C001",
    "text": "市场操纵与内幕叙事只能作为历史案例。",
    "source_refs": ["S001#C001-P0001"],
}


def _asset(**overrides):
    argument = {
        "argument_id": "S001-A01",
        "argument": "市场操纵与内幕叙事只能作为历史案例。",
        "statement_type": "原文主张",
        "evidence": [{"claim": "市场操纵与内幕叙事只能作为历史案例。", "source_refs": ["S001#C001-P0001"]}],
        "source_refs": ["S001#C001-P0001"],
        "confidence": "中",
        "confidence_basis": "单一直接段落支持。",
        "section_path": ["第一章"],
    }
    argument.update(overrides)
    return {
        "schema_version": "1.3",
        "mode": "single",
        "metadata": {
            "title": "夹具书",
            "source_ids": ["S001"],
            "asset_version": "v1",
            "reading_contract": {
                "scope": "thematic",
                "reading_mode": "fresh",
                "target_chapters": ["C001"],
                "target_themes": ["测试主题"],
                "chapter_disposition_file": "extracted/src/quality/chapter-disposition.json",
            },
            "citation_coverage": {"chapters_with_text": 1, "chapters_cited": 1, "cited_ratio": 1.0, "uncited_chapters": []},
            "reader_status": "not_tested",
        },
        "core_arguments": [argument],
        "theme_tree": [{"theme": "测试主题", "argument_ids": ["S001-A01"]}],
        "key_concepts": [],
        "action_guide": [],
        "limitations": [],
    }


class _ResultsBase(unittest.TestCase):
    """results-dir 基建：content.md + parents.jsonl + manifest + disposition。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        results = Path(self.temp.name)
        extract = results / "extracted" / "src"
        write_json(extract / "manifest.json", {"source_id": "S001"})
        (extract / "content.md").write_text(CONTENT, encoding="utf-8")
        write_jsonl(extract / "parents.jsonl", [PARA])
        write_json(
            extract / "quality" / "chapter-disposition.json",
            {"source_id": "S001", "chapters": [{"chapter_id": "C001", "status": "read_cited", "cited_by": ["S001-A01"]}]},
        )
        self.results = results
        self.quality = results / "quality"
        self.quality.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, script, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / script), "--results-dir", str(self.results), *extra],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=CHILD_ENV,
        )


class VerifyRefsQuarantineTests(_ResultsBase):
    """P1 隔离区：未解析锚点必须留痕，且只增不减。"""

    def setUp(self):
        super().setUp()
        write_json(self.results / "single" / "a.json", _asset())

    def _quarantine(self):
        return json.loads((self.quality / "anchor-quarantine.json").read_text(encoding="utf-8"))

    def test_all_resolved_no_quarantine_file(self):
        proc = self._run("core/verify_refs.py", "--output", str(self.quality / "reference-integrity.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads((self.quality / "reference-integrity.json").read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["missing_refs"], 0)
        self.assertFalse((self.quality / "anchor-quarantine.json").exists())

    def test_missing_ref_lands_in_quarantine(self):
        asset = _asset()
        # argument 与 evidence 两层都挂上坏锚点（iter_refs 两处都收）
        asset["core_arguments"][0]["source_refs"] = ["S001#C001-P0001", "S001#C001-P0099"]
        asset["core_arguments"][0]["evidence"][0]["source_refs"] = ["S001#C001-P0099"]
        write_json(self.results / "single" / "a.json", asset)

        proc = self._run("core/verify_refs.py", "--output", str(self.quality / "reference-integrity.json"))
        self.assertEqual(proc.returncode, 1)
        report = json.loads((self.quality / "reference-integrity.json").read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["missing_refs"], 2)

        entries = self._quarantine()["quarantined"]
        self.assertEqual(len(entries), 1, "同一 (asset, location, ref) 只登记一次")
        self.assertEqual(entries[0]["ref"], "S001#C001-P0099")
        self.assertEqual(entries[0]["asset"], "single/a.json")
        self.assertIn("location", entries[0])
        self.assertIn("first_seen", entries[0])

    def test_quarantine_is_append_only(self):
        """已有隔离文件时：新锚点追加，历史条目不删不改；同一锚点不重复追加。"""
        asset = _asset()
        asset["core_arguments"][0]["source_refs"] = ["S001#C001-P0001", "S001#C001-P0099"]
        asset["core_arguments"][0]["evidence"][0]["source_refs"] = ["S001#C001-P0099"]
        write_json(self.results / "single" / "a.json", asset)
        self._run("core/verify_refs.py", "--output", str(self.quality / "reference-integrity.json"))

        old = self._quarantine()
        old["quarantined"].append(
            {"ref": "MANUAL-MARKER", "asset": "history", "location": "$.x", "first_seen": "2020-01-01T00:00:00Z", "reason": "legacy"}
        )
        (self.quality / "anchor-quarantine.json").write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")

        # 修复资产后重跑：marker 必须还在（只增不减），坏锚点只登记一次
        write_json(self.results / "single" / "a.json", _asset())
        self._run("core/verify_refs.py", "--output", str(self.quality / "reference-integrity.json"))
        refs = [e["ref"] for e in self._quarantine()["quarantined"]]
        self.assertIn("MANUAL-MARKER", refs)
        self.assertEqual(refs.count("S001#C001-P0099"), 1, "同一锚点不重复追加")

    def test_resolved_refs_leave_history_untouched(self):
        """历史隔离条目与当前全绿并存：不因本次 0 缺失而清空历史。"""
        (self.quality / "anchor-quarantine.json").write_text(
            json.dumps(
                {"quarantined": [{"ref": "HISTORY", "asset": "old", "location": "$", "first_seen": "2020-01-01T00:00:00Z"}]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        proc = self._run("core/verify_refs.py", "--output", str(self.quality / "reference-integrity.json"))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual([e["ref"] for e in self._quarantine()["quarantined"]], ["HISTORY"])


class CitationPrecisionTests(_ResultsBase):
    """P2 引用精确率：锚点与主张的相关性分布（Exclusivity 视角）。"""

    def setUp(self):
        super().setUp()
        # 再造一段无关正文，用于构造"锚点夹带无关段"
        extract = self.results / "extracted" / "src"
        extract.joinpath("content.md").write_text(
            CONTENT + "\n<!-- S001#C001-P0002 -->\n<!-- pages: 3 -->\n今天天气很好，适合散步。\n", encoding="utf-8"
        )
        write_jsonl(
            extract / "parents.jsonl",
            [
                PARA,
                {"chapter_id": "C001", "text": "今天天气很好，适合散步。", "source_refs": ["S001#C001-P0002"]},
            ],
        )
        write_json(self.results / "single" / "a.json", _asset())

    def _evidence(self, output="evidence-relevance.json"):
        self._run("core/verify_evidence.py", "--output", str(self.quality / output))
        return json.loads((self.quality / "evidence-relevance.json").read_text(encoding="utf-8"))

    def test_precision_is_1_when_anchor_supports_claim(self):
        report = self._evidence()
        precision = report["citation_precision"]
        # 论点级并集去重（argument_refs 唯一定义）：evidence 锚点是顶层子集时不重复计
        self.assertEqual(precision["total_anchors"], 1)
        self.assertEqual(precision["supporting_anchors"], 1)
        self.assertEqual(precision["arguments_completed"], 1)
        self.assertEqual(precision["precision"], 1.0)

    def test_precision_flags_unrelated_anchor(self):
        asset = _asset()
        # argument 层挂 [P0001, P0002]，evidence 层仍只挂 [P0001]
        asset["core_arguments"][0]["source_refs"] = ["S001#C001-P0001", "S001#C001-P0002"]
        write_json(self.results / "single" / "a.json", asset)
        report = self._evidence()
        precision = report["citation_precision"]
        # 论点级并集去重：{P0001, P0002} 两个锚点，P0002 与论点无关
        self.assertEqual(precision["total_anchors"], 2)
        self.assertEqual(precision["supporting_anchors"], 1)
        self.assertEqual(precision["arguments_completed"], 0)
        self.assertLess(precision["precision"], 1.0)
        self.assertTrue(precision["unrelated"])
        self.assertIn("S001#C001-P0002", precision["unrelated"][0]["ref"])

    def test_precision_skips_no_anchor_claims(self):
        """无锚点 claim 不计入精确率（那是 verify_refs 的管辖）。"""
        from core.verify_evidence import citation_precision

        def _resolve(ref):
            return "", "unresolved"

        result = citation_precision(
            {"claim": "无锚点主张", "source_refs": []}, _resolve, 0.15
        )
        self.assertIsNone(result)

    def test_anchor_supported_by_evidence_counts_as_supporting(self):
        """R5 缺陷修复：锚点只要被任一条 evidence 高重叠支持即算支持性锚点。

        真书采样（S001-A01）暴露的口径缺陷：长论点的整体文本对逐字来源锚点
        重叠被稀释（0.045），但 evidence 层对同锚点 overlap=1.0——按论点级
        判定会把逐字来源误标为无关。正确口径与 argument_refs 并集定义一致：
        锚点属于论点 ⇔ 它支撑 argument 顶层或某条 evidence。"""
        from core.verify_evidence import citation_precision

        # 论点文本很长且与 P0002 无词汇重叠，但 evidence[0] 逐字来自 P0002
        argument = {
            "argument_id": "S001-A01",
            "argument": "这是一个很长的论点文本，讨论完全不同的主题：宏观经济的周期波动与利率传导机制。",
            "source_refs": ["S001#C001-P0001", "S001#C001-P0002"],
            "evidence": [
                {"claim": "完全不同的句子甲。", "source_refs": ["S001#C001-P0001"]},
                {"claim": "市场操纵与内幕叙事只能作为历史案例。", "source_refs": ["S001#C001-P0002"]},
            ],
        }
        texts = {
            "S001#C001-P0001": "宏观经济的周期波动影响利率传导机制，进而影响资产价格。",
            "S001#C001-P0002": "市场操纵与内幕叙事只能作为历史案例。",
        }

        def _resolve(ref):
            return texts.get(ref, ""), "paragraph"

        result = citation_precision(argument, _resolve, 0.15)
        # 两个锚点都被各自 evidence 逐字支持 → 全部 supporting
        self.assertEqual(result["total_anchors"], 2)
        self.assertEqual(result["supporting_anchors"], 2)
        self.assertEqual(result["precision"], 1.0)
        self.assertEqual(result["unrelated"], [])

    def test_truly_unrelated_anchor_still_flagged(self):
        """修复不得放水：真无关（不被任何 evidence 支持）仍判无关。"""
        from core.verify_evidence import citation_precision

        argument = {
            "argument_id": "S001-A01",
            "argument": "市场操纵与内幕叙事只能作为历史案例。",
            "source_refs": ["S001#C001-P0001", "S001#C001-P0002"],
            "evidence": [
                {"claim": "市场操纵与内幕叙事只能作为历史案例。", "source_refs": ["S001#C001-P0001"]},
            ],
        }
        texts = {
            "S001#C001-P0001": "市场操纵与内幕叙事只能作为历史案例。",
            "S001#C001-P0002": "今天天气很好，适合散步。",
        }

        def _resolve(ref):
            return texts.get(ref, ""), "paragraph"

        result = citation_precision(argument, _resolve, 0.15)
        self.assertEqual(result["supporting_anchors"], 1)
        self.assertEqual(len(result["unrelated"]), 1)
        self.assertEqual(result["unrelated"][0]["ref"], "S001#C001-P0002")


class CitationPrecisionGateTests(_ResultsBase):
    """R5 软门禁：--max-unrelated-rate。真实书采样（8 个"无关"锚点人工判定：
    支撑-改写 4、支撑-部分/逐字 3、弱相关 1、真实夹带 0）证明无关判定主要是
    确定性度量的边界（改写/部分支撑），故只做比例软门禁，不做逐条硬阻断。"""

    def setUp(self):
        super().setUp()
        extract = self.results / "extracted" / "src"
        extract.joinpath("content.md").write_text(
            CONTENT + "\n<!-- S001#C001-P0002 -->\n<!-- pages: 3 -->\n今天天气很好，适合散步。\n", encoding="utf-8"
        )
        write_jsonl(
            extract / "parents.jsonl",
            [
                PARA,
                {"chapter_id": "C001", "text": "今天天气很好，适合散步。", "source_refs": ["S001#C001-P0002"]},
            ],
        )
        # 论点挂 2 锚点（1 无关）→ unrelated_rate = 1/2 = 0.5
        asset = _asset()
        asset["core_arguments"][0]["source_refs"] = ["S001#C001-P0001", "S001#C001-P0002"]
        write_json(self.results / "single" / "a.json", asset)

    def test_rate_under_limit_passes(self):
        proc = self._run(
            "core/verify_evidence.py",
            "--output", str(self.quality / "evidence-relevance.json"),
            "--max-unrelated-rate", "0.6",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_rate_over_limit_fails_with_report(self):
        proc = self._run(
            "core/verify_evidence.py",
            "--output", str(self.quality / "evidence-relevance.json"),
            "--max-unrelated-rate", "0.3",
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("unrelated_rate", proc.stdout)

    def test_no_flag_means_report_only(self):
        """不传参数 = 只出报告不拦截（与 --max-low-rate 同款契约）。"""
        proc = self._run("core/verify_evidence.py", "--output", str(self.quality / "evidence-relevance.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class CompletionReportPrecisionTests(unittest.TestCase):
    """完成度报告消费 evidence-relevance.json 的精确率并进薄弱点。"""

    def _diagnose_with(self, precision):
        from funnelread.reports.completion import SourceReport, _diagnose

        report = SourceReport(source_id="S001")
        report.arguments = 2
        report.disposition = {"read_cited": 1}
        report.citation_precision = precision
        _diagnose(report)
        return report

    def test_weak_point_for_low_precision(self):
        report = self._diagnose_with(
            {
                "total_anchors": 10,
                "supporting_anchors": 4,
                "precision": 0.4,
                "unrelated": [{"argument_id": "S001-A01", "ref": "S001#C001-P0002"}],
            }
        )
        joined = " ".join(report.weak_points)
        self.assertIn("引用精确率", joined)
        self.assertIn("S001#C001-P0002", joined)
    def test_no_weak_point_when_precision_high(self):
        report = self._diagnose_with(
            {"total_anchors": 10, "supporting_anchors": 10, "precision": 1.0, "unrelated": []}
        )
        self.assertNotIn("引用精确率", " ".join(report.weak_points))


class ProjectionLeakTests(_ResultsBase):
    """P1 投影泄漏检测：人读字段不得含内部字段名。"""

    def _leak(self):
        return json.loads((self.quality / "projection-leak.json").read_text(encoding="utf-8"))

    def test_clean_asset_passes(self):
        write_json(self.results / "single" / "a.json", _asset())
        proc = self._run("core/check_projection_leak.py", "--output", str(self.quality / "projection-leak.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self._leak()["summary"]["critical"], 0)

    def test_leaked_field_name_is_critical(self):
        asset = _asset()
        asset["core_arguments"][0]["argument"] = "论点正文提到 source_refs 与 basis_refs 属于内部字段。"
        write_json(self.results / "single" / "a.json", asset)
        proc = self._run("core/check_projection_leak.py", "--output", str(self.quality / "projection-leak.json"))
        self.assertEqual(proc.returncode, 1)
        report = self._leak()
        self.assertEqual(report["summary"]["critical"], 1)
        issue = report["assets"][0]["issues"][0]
        self.assertEqual(issue["kind"], "projection_leak")
        self.assertIn("source_refs", issue["detail"])

    def test_technical_layers_exempt(self):
        """技术层（revision notes 等）合法提及字段名，不受检查。"""
        asset = _asset()
        asset["metadata"]["revision_notes"] = ["v2 只补 display.key_points；source_refs 未动"]
        write_json(self.results / "single" / "a.json", asset)
        proc = self._run("core/check_projection_leak.py", "--output", str(self.quality / "projection-leak.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
