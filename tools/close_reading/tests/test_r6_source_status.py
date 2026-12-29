#!/usr/bin/env python3
"""R6 认识论补丁（借 deep-read-summarize 的 sourceStatus 三态）。

问题：我们把"提取流程跑完了"当成"拿到了全文"，`extraction_status` 一律标
`complete`。但 PDF/OCR/网页/EPUB 的提取**无法确认完整性**——提取跑完不等于
原文都在。把这两件事混成一个 `complete`，等于用一个乐观默认值吞掉了不确定性。

修正后的语义（与本仓"真实 > 流畅"一致）：

| 值 | 含义 | 何时可用 |
|---|---|---|
| `complete` | 取得的文本与用户提供的本地纯文本**逐字节一致** | **只有**本地纯文本（md/txt/html）直接摄取 |
| `partial` | 已知缺了具体内容（如缺页、缺章、OCR 失败段） | 有明确缺口记录时 |
| `unknown` | 提取已完成但**完整性无法确认**（PDF/OCR/EPUB/网页/视频字幕） | 上述后端一律 |
| `insufficient` | 内容不足以支撑精读 | 正文过短/为空 |

关键纪律：`unknown` 下即使所有门禁通过，也**不得**断言取得了原始来源全文。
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


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class SourceStatusTaxonomyTests(unittest.TestCase):
    """枚举层：四个值都合法，且旧值不被误判。"""

    def test_enum_accepts_unknown(self):
        from lib.schema import enum

        self.assertIn("unknown", enum("extraction_status"))

    def test_enum_still_accepts_legacy_values(self):
        from lib.schema import enum

        for value in ("complete", "partial", "insufficient"):
            self.assertIn(value, enum("extraction_status"))

    def test_schema_json_is_single_source(self):
        """output-schema.json 必须与代码枚举一致（唯一真源纪律）。"""
        data = json.loads((ROOT / "references" / "output-schema.json").read_text(encoding="utf-8"))
        self.assertEqual(
            set(data["enums"]["extraction_status"]),
            {"complete", "partial", "unknown", "insufficient"},
        )

    def test_core_asset_validator_accepts_unknown(self):
        from funnelread.core.asset import _validate_asset_minimal

        asset = {
            "schema_version": "1.3",
            "mode": "single",
            "metadata": {
                "title": "t",
                "source_ids": ["S001"],
                "text_type": "book",
                "extraction_status": "unknown",
                "missing_information": [],
            },
            "core_arguments": [],
            "theme_tree": [],
        }
        problems = _validate_asset_minimal(asset)
        self.assertFalse(
            [p for p in problems if "extraction_status" in p],
            f"unknown 不应被判非法：{problems}",
        )


class BackendToStatusTests(unittest.TestCase):
    """映射层：提取后端 → 来源状态。这是本次修正的核心规则。"""

    def test_local_plain_text_is_complete(self):
        from funnelread.engine.source_status import status_for_backend

        self.assertEqual(status_for_backend("plain"), "complete")
        self.assertEqual(status_for_backend("markdown"), "complete")
        self.assertEqual(status_for_backend("html"), "complete")

    def test_extraction_backends_are_unknown(self):
        """PDF/OCR/EPUB/网页/视频字幕：提取完成 ≠ 全文在。"""
        from funnelread.engine.source_status import status_for_backend

        for backend in ("text", "ocr", "docling", "vision", "epub", "web", "video"):
            self.assertEqual(
                status_for_backend(backend),
                "unknown",
                f"{backend} 的完整性无法确认，必须标 unknown",
            )

    def test_known_gaps_upgrade_unknown_to_partial(self):
        """有明确缺口记录时，unknown 让位给 partial（partial 比 unknown 更精确）。"""
        from funnelread.engine.source_status import status_for_backend

        self.assertEqual(status_for_backend("text", known_gaps=["缺第 12 页"]), "partial")
        self.assertEqual(status_for_backend("plain", known_gaps=["缺附录"]), "partial")

    def test_missing_or_empty_text_is_insufficient(self):
        from funnelread.engine.source_status import status_for_backend

        self.assertEqual(status_for_backend("plain", text_length=0), "insufficient")
        self.assertEqual(status_for_backend("text", text_length=5), "insufficient")

    def test_unknown_backend_is_conservative(self):
        """未知后端不得乐观地判 complete。"""
        from funnelread.engine.source_status import status_for_backend

        self.assertEqual(status_for_backend("something-new"), "unknown")
        self.assertEqual(status_for_backend(""), "unknown")


class AssembleUsesSourceStatusTests(unittest.TestCase):
    """装配层：不再硬编码 complete。"""

    def test_assemble_defaults_to_unknown_for_pdf_backend(self):
        from funnelread.engine.assemble import assemble_asset
        from funnelread.core.contract import ReadingContract

        contract = ReadingContract(
            scope="thematic",
            reading_mode="fresh",
            target_chapters=["C001"],
            target_themes=["t"],
        )
        asset = assemble_asset(
            "S001", "书", {"clusters": [], "actions": [], "boundaries": [], "concepts": []},
            {"C001": "第一章"},
            contract=contract,
            dispositions=[],
            source_backend="text",
        )
        self.assertEqual(asset["metadata"]["extraction_status"], "unknown")

    def test_assemble_complete_for_plain_text(self):
        from funnelread.engine.assemble import assemble_asset
        from funnelread.core.contract import ReadingContract

        contract = ReadingContract(
            scope="thematic",
            reading_mode="fresh",
            target_chapters=["C001"],
            target_themes=["t"],
        )
        asset = assemble_asset(
            "S001", "书", {"clusters": [], "actions": [], "boundaries": [], "concepts": []},
            {"C001": "第一章"},
            contract=contract,
            dispositions=[],
            source_backend="plain",
        )
        self.assertEqual(asset["metadata"]["extraction_status"], "complete")


class UnknownStatusDisclosureTests(unittest.TestCase):
    """披露层：unknown 必须在人读产物里说清楚，不能只躺在 JSON 里。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name)
        extract = self.results / "extracted" / "src"
        write_json(extract / "manifest.json", {"source_id": "S001", "extraction": {"backend": "text"}})
        (extract / "content.md").write_text(
            "<!-- S001#C001 -->\n<!-- pages: 1 -->\n## 第一章\n"
            "<!-- S001#C001-P0001 -->\n<!-- pages: 1 -->\n市场操纵只能作为历史案例。\n",
            encoding="utf-8",
        )
        self.asset = {
            "schema_version": "1.3",
            "mode": "single",
            "metadata": {
                "title": "夹具书",
                "source_ids": ["S001"],
                "text_type": "book",
                "asset_version": "v1",
                "extraction_status": "unknown",
                "missing_information": [],
                "reading_contract": {
                    "scope": "thematic",
                    "reading_mode": "fresh",
                    "target_chapters": ["C001"],
                    "target_themes": ["测试主题"],
                    "chapter_disposition_file": "extracted/src/quality/chapter-disposition.json",
                },
                "citation_coverage": {
                    "chapters_with_text": 1, "chapters_cited": 1,
                    "cited_ratio": 1.0, "uncited_chapters": [],
                },
                "reader_status": "not_tested",
            },
            "core_arguments": [{
                "argument_id": "S001-A01",
                "argument": "市场操纵只能作为历史案例。",
                "statement_type": "原文主张",
                "evidence": [{"claim": "市场操纵只能作为历史案例。", "source_refs": ["S001#C001-P0001"]}],
                "source_refs": ["S001#C001-P0001"],
                "confidence": "中",
                "confidence_basis": "单一直接段落支持。",
                "section_path": ["第一章"],
            }],
            "theme_tree": [{"theme": "测试主题", "argument_ids": ["S001-A01"]}],
            "key_concepts": [],
            "action_guide": [],
            "limitations": [],
        }
        write_json(self.results / "single" / "a.json", self.asset)

    def tearDown(self):
        self.temp.cleanup()

    def test_projection_declares_source_unknown(self):
        """report-v1 的边界行必须带 source=unknown，读者一眼看到来源不完整。"""
        sys.path.insert(0, str(SCRIPTS))
        import render_report

        asset_path = self.results / "single" / "a.json"
        markdown = render_report.render(self.asset, asset_path)
        self.assertIn("source=unknown", markdown, "投影必须披露来源完整性状态")

    def test_projection_declares_source_complete(self):
        sys.path.insert(0, str(SCRIPTS))
        import render_report

        self.asset["metadata"]["extraction_status"] = "complete"
        write_json(self.results / "single" / "a.json", self.asset)
        asset_path = self.results / "single" / "a.json"
        markdown = render_report.render(self.asset, asset_path)
        self.assertIn("source=complete", markdown)


if __name__ == "__main__":
    unittest.main()
