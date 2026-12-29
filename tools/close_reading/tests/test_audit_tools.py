#!/usr/bin/env python3

import json
import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))
import unittest
from pathlib import Path

from ingest.apply_visual_corrections import apply_corrections, collect_corrections
from lib.source_registry import discover_sources, portable_path, relative_source_dir
from core.evaluate_assets import score_asset
from core.verify_refs import ref_exists, build_markers
from core.verify_evidence import tokenize


class AuditToolsTests(unittest.TestCase):
    def test_paragraph_ref_and_range(self):
        markers = build_markers("<!-- S001#C004-P0004 -->\ntext\n<!-- S001#C004-P0005 -->\nmore")
        self.assertTrue(ref_exists("S001#C004-P0004", markers))
        self.assertTrue(ref_exists("S001#C004-P0004-P0005", markers))
        self.assertFalse(ref_exists("S001#C004-P0006", markers))

    def test_page_ref(self):
        markers = build_markers("<!-- Page 18 -->\ntext\n<!-- pages: 19 -->\nmore")
        self.assertTrue(ref_exists("S001#p.18", markers))
        self.assertTrue(ref_exists("S001#p.18-19", markers))
        self.assertFalse(ref_exists("S001#p.20", markers))

    def test_visual_corrections_are_whitespace_tolerant_and_skipped_when_flagged(self):
        record = {"observations": [{"page": 5, "ocr_corrections": [
            {"ocr": "出类拔荃", "visual": "出类拔萃"},
            {"ocr": "结构说明", "visual": "表格", "applies_to_text": False},
        ]}]}
        corrections = collect_corrections(record)
        corrected, counts = apply_corrections("成功者是出类\n拔荃的少数人。结构说明", corrections)
        self.assertIn("出类拔萃", corrected)
        self.assertIn("结构说明", corrected)
        self.assertEqual(counts, [1, 0])

    def test_source_registry_discovers_by_manifest_not_folder_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            extracted = root / "extracted" / "arbitrary-folder-name"
            extracted.mkdir(parents=True)
            (extracted / "manifest.json").write_text(
                json.dumps({"source_id": "S777"}), encoding="utf-8"
            )
            self.assertEqual(discover_sources(root), {"S777": extracted})
            self.assertEqual(relative_source_dir(root, "S777"), "extracted/arbitrary-folder-name")
            self.assertEqual(portable_path(extracted, root), "extracted/arbitrary-folder-name")

    def test_score_asset_matches_relative_ref_report_with_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            asset_dir = root / "single"
            asset_dir.mkdir()
            asset = asset_dir / "sample.json"
            asset.write_text(json.dumps({
                "mode": "single",
                "core_arguments": [{"claim": "x"}],
                "metadata": {"reading_coverage": {"complete": True, "covered_chunks": 1, "total_chunks": 1}},
                "limitations": ["x"],
                "ai_usage": {"reasoning_boundaries": ["x"]},
            }, ensure_ascii=False), encoding="utf-8")
            ref_report = {"assets": [{"file": "single\\sample.json", "total_refs": 3, "missing_refs": [{"ref": "bad"}]}]}
            evidence_report = {"low_overlap_items": []}
            result = score_asset(asset, ref_report, evidence_report, root)
            self.assertIn("3 refs", result["checks"]["ref_existence"]["detail"])
            self.assertEqual(result["checks"]["ref_existence"]["score"], 0.0)

    def test_tokenize_extracts_bigrams_and_words(self):
        tokens = tokenize("长期投资与 ETF 配置")
        self.assertIn("2:长期", tokens)
        self.assertIn("w:etf", tokens)


if __name__ == "__main__":
    unittest.main()
