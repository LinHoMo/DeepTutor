"""compare_engines / record_provenance 的测试。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from ingest import compare_engines  # noqa: E402
from ingest import record_provenance  # noqa: E402


class CompareEnginesTest(unittest.TestCase):
    def test_identical_text_has_zero_cer(self):
        text = "股票投资只能使用余钱，余钱要能承受净值波动。"
        self.assertEqual(compare_engines.cer(compare_engines.normalize(text), compare_engines.normalize(text)), 0.0)

    def test_deletion_raises_cer(self):
        golden = compare_engines.normalize("股票投资只能使用余钱，余钱要能承受净值波动。")
        candidate = compare_engines.normalize("股票投资只能使用余钱。")
        self.assertGreaterEqual(compare_engines.cer(golden, candidate), 0.5)

    def test_number_recall_reports_missing(self):
        recall, missing = compare_engines.number_recall("1558 点、2245 点、6124 点", "1558点、6124点")
        self.assertEqual(missing, ["2245"])
        self.assertAlmostEqual(recall, 2 / 3, places=4)

    def test_page_split_uses_physical_numbers(self):
        pages = compare_engines.split_pages("<!-- Page 5 -->\n甲\n<!-- Page 20 -->\n乙\n")
        self.assertEqual(pages[5].strip(), "甲")
        self.assertEqual(pages[20].strip(), "乙")


class ProvenanceTest(unittest.TestCase):
    def test_vision_layer_is_marked_unreproducible_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp)
            book = results / "extracted" / "demo"
            book.mkdir(parents=True)
            (results / "quality").mkdir()
            manifest = {"source_id": "S999", "source_pages": 3, "source_sha256": "ABC",
                        "extraction": {"backend": "vision", "tool": "model vision transcription"}}
            (book / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            record = record_provenance.build_record(manifest, {"scope": "1-3"}, results)
            self.assertFalse(record["reproducible"])
            self.assertIn("模型名与版本", record["missing_fields"])
            again = record_provenance.build_record({"extraction": record}, {}, results)
            self.assertEqual(again["frozen_at"], record["frozen_at"])
            self.assertEqual(again["missing_fields"], record["missing_fields"])


if __name__ == "__main__":
    unittest.main()
