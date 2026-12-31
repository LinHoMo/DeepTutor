#!/usr/bin/env python3
"""R7：让来源状态真正被消费，而不是只躺在 JSON 里。

R6 把 `unknown` 写进了资产，但**体检报告不读它、门禁不查它**——等于又把它
吞掉了一次，只是换了个地方。这个文件钉住三件事：

1. `status --detailed` 必须显示来源状态，且 `unknown` 进薄弱点；
2. `report-v1` 的 30 秒版必须提到来源状态（读者先看到的就是它）；
3. 门禁：`reader_status=blind`（声称真人验证）而 `extraction_status=unknown`
   （来源都不完整）时判 critical——**在残缺来源上做真人盲评，结论不可外推**。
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
sys.path.insert(0, str(ROOT))


class CompletionReportConsumesSourceStatus(unittest.TestCase):
    """体检报告：来源状态要出现在薄弱点里。"""

    def _diagnose(self, extraction_status, reader_status="not_tested"):
        from funnelread.reports.completion import SourceReport, _diagnose

        report = SourceReport(source_id="S001")
        report.arguments = 2
        report.disposition = {"read_cited": 1}
        report.reader_status = reader_status
        report.extraction_status = extraction_status
        _diagnose(report)
        return report

    def test_unknown_is_a_weak_point(self):
        report = self._diagnose("unknown")
        joined = " ".join(report.weak_points)
        self.assertIn("来源", joined, f"unknown 必须进薄弱点：{report.weak_points}")
        self.assertIn("未确认", joined)

    def test_complete_is_not_a_weak_point(self):
        report = self._diagnose("complete")
        self.assertNotIn("来源完整性", " ".join(report.weak_points))

    def test_partial_is_a_weak_point(self):
        report = self._diagnose("partial")
        self.assertIn("不完整", " ".join(report.weak_points))

    def test_render_text_shows_source_status(self):
        from funnelread.reports.completion import render_text

        report = {
            "project": "夹具",
            "sources": [{
                "source_id": "S001", "title": "书", "scope": "thematic",
                "arguments": 1, "anchors": 1, "reader_status": "not_tested",
                "extraction_status": "unknown",
                "disposition": {"read_cited": 1}, "confidence": {}, "statement_types": {},
                "gates": [], "weak_points": [], "next_steps": [],
            }],
            "reading_cost": {},
        }
        text = render_text(report)
        self.assertIn("来源", text)
        self.assertIn("未确认", text)


class ProjectionThirtySecondsShowsSource(unittest.TestCase):
    """投影：30 秒版要让读者第一眼看到来源状态。"""

    def _render(self, extraction_status):
        sys.path.insert(0, str(SCRIPTS))
        import render_report

        asset = {
            "schema_version": "1.3",
            "mode": "single",
            "metadata": {
                "title": "夹具书",
                "source_ids": ["S001"],
                "text_type": "book",
                "asset_version": "v1",
                "extraction_status": extraction_status,
                "missing_information": [],
                "reading_contract": {
                    "scope": "thematic", "reading_mode": "fresh",
                    "target_chapters": ["C001"], "target_themes": ["t"],
                    "chapter_disposition_file": "x.json",
                },
                "citation_coverage": {
                    "chapters_with_text": 1, "chapters_cited": 1,
                    "cited_ratio": 1.0, "uncited_chapters": [],
                },
                "reader_status": "not_tested",
            },
            "core_topic": {"question": "q", "conclusion": "c", "source_refs": ["S001#C001-P0001"]},
            "core_arguments": [{
                "argument_id": "S001-A01",
                "argument": "市场操纵只能作为历史案例。",
                "statement_type": "原文主张",
                "evidence": [{"claim": "市场操纵只能作为历史案例。", "source_refs": ["S001#C001-P0001"]}],
                "source_refs": ["S001#C001-P0001"],
                "confidence": "中", "confidence_basis": "单段。",
                "section_path": ["第一章"],
            }],
            "theme_tree": [{"theme": "t", "argument_ids": ["S001-A01"]}],
            "key_concepts": [], "action_guide": [], "limitations": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.json"
            path.write_text(json.dumps(asset, ensure_ascii=False), encoding="utf-8")
            return render_report.render(asset, path)

    def test_unknown_shown_in_thirty_seconds(self):
        markdown = self._render("unknown")
        head = markdown.split("## 论点地图")[0]
        self.assertIn("来源", head, "30 秒版必须提到来源状态")
        self.assertIn("未确认", head)

    def test_complete_also_stated(self):
        markdown = self._render("complete")
        head = markdown.split("## 论点地图")[0]
        self.assertIn("完整", head)


class BlindOnIncompleteSourceIsCritical(unittest.TestCase):
    """门禁：在 unknown 来源上声称真人盲评 → critical。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name)
        extract = self.results / "extracted" / "src"
        extract.mkdir(parents=True)
        (extract / "manifest.json").write_text(json.dumps({"source_id": "S001"}), encoding="utf-8")
        (extract / "content.md").write_text(
            "<!-- S001#C001 -->\n<!-- pages: 1 -->\n## 第一章\n"
            "<!-- S001#C001-P0001 -->\n<!-- pages: 1 -->\n市场操纵只能作为历史案例。\n",
            encoding="utf-8",
        )
        self.extract = extract

    def tearDown(self):
        self.temp.cleanup()

    def _asset(self, extraction_status, reader_status):
        asset = {
            "schema_version": "1.3",
            "mode": "single",
            "metadata": {
                "title": "夹具", "source_ids": ["S001"], "text_type": "book",
                "asset_version": "v1",
                "extraction_status": extraction_status,
                "missing_information": ["来源状态 unknown：完整性未确认。"] if extraction_status != "complete" else [],
                "reader_status": reader_status,
                "reading_contract": {
                    "scope": "thematic", "reading_mode": "fresh",
                    "target_chapters": ["C001"], "target_themes": ["t"],
                    "chapter_disposition_file": "extracted/src/quality/chapter-disposition.json",
                },
                "citation_coverage": {
                    "chapters_with_text": 1, "chapters_cited": 1,
                    "cited_ratio": 1.0, "uncited_chapters": [],
                },
            },
            "core_arguments": [{
                "argument_id": "S001-A01", "argument": "市场操纵只能作为历史案例。",
                "statement_type": "原文主张",
                "evidence": [{"claim": "市场操纵只能作为历史案例。", "source_refs": ["S001#C001-P0001"]}],
                "source_refs": ["S001#C001-P0001"],
                "confidence": "中", "confidence_basis": "单段。", "section_path": ["第一章"],
            }],
            "theme_tree": [{"theme": "t", "argument_ids": ["S001-A01"]}],
            "key_concepts": [], "action_guide": [], "limitations": [],
        }
        quality = self.extract / "quality"
        quality.mkdir(parents=True, exist_ok=True)
        (quality / "chapter-disposition.json").write_text(
            json.dumps({"source_id": "S001", "chapters": [
                {"chapter_id": "C001", "status": "read_cited", "cited_by": ["S001-A01"]}
            ]}), encoding="utf-8")
        path = self.results / "single" / "a.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asset, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _check(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "core" / "check_asset_quality.py"),
             "--results-dir", str(self.results),
             "--output", str(self.results / "quality" / "asset-quality.json")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=CHILD_ENV,
        )
        report = json.loads((self.results / "quality" / "asset-quality.json").read_text(encoding="utf-8"))
        kinds = [i["kind"] for a in report["assets"] for i in a.get("issues", [])]
        return proc, kinds

    def test_blind_on_unknown_source_is_critical(self):
        self._asset("unknown", "blind")
        proc, kinds = self._check()
        self.assertIn("blind_on_incomplete_source", kinds)
        self.assertEqual(proc.returncode, 1)

    def test_model_blind_on_unknown_source_is_warning_only(self):
        """model_blind（隔离模型）不是真人，不判 critical——但仍然是提示。"""
        self._asset("unknown", "model_blind")
        _proc, kinds = self._check()
        self.assertNotIn("blind_on_incomplete_source", kinds)

    def test_blind_on_complete_source_is_fine(self):
        self._asset("complete", "blind")
        _proc, kinds = self._check()
        self.assertNotIn("blind_on_incomplete_source", kinds)


if __name__ == "__main__":
    unittest.main()
