#!/usr/bin/env python3

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from core.prepare_book import PreparationError, prepare_book  # noqa: E402

BOOK = ROOT / "tests" / "fixtures" / "plain-text" / "unheaded.md"


class StructureMapTests(unittest.TestCase):
    def test_semantic_map_rebuilds_contiguous_chapters(self):
        structure = {
            "schema_version": "1.0",
            "source_id": "S901",
            "strategy": "semantic",
            "sections": [
                {"title": "事实与结论", "level": 1, "paragraph_start": 1, "paragraph_end": 2},
                {"title": "边界与反证", "level": 1, "paragraph_start": 3, "paragraph_end": 4},
            ],
        }
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "out"
            manifest = prepare_book(BOOK, out, "S901", structure_map=structure, structure_map_source="map.json")
            self.assertEqual(manifest["statistics"]["chapter_count"], 2)
            self.assertEqual(manifest["statistics"]["paragraph_count"], 4)
            self.assertEqual(manifest["structure"]["origin"], "model_section_map")
            self.assertEqual(manifest["structure"]["section_count"], 2)
            self.assertTrue(manifest["structure"]["coverage_complete"])
            self.assertTrue(manifest["structure"]["sha256"])
            self.assertTrue(any("section map" in warning for warning in manifest["warnings"]))
            parents = [json.loads(line) for line in (out / "parents.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual({chunk["chapter_id"] for chunk in parents}, {"C001", "C002"})
            quality = json.loads((out / "quality.json").read_text(encoding="utf-8"))
            self.assertTrue(quality["parent_coverage_complete"])

    def test_gap_or_overlap_is_rejected(self):
        structure = {
            "schema_version": "1.0",
            "source_id": "S901",
            "strategy": "semantic",
            "sections": [
                {"title": "只覆盖第一段", "level": 1, "paragraph_start": 1, "paragraph_end": 1},
                {"title": "跳过第二段", "level": 1, "paragraph_start": 3, "paragraph_end": 4},
            ],
        }
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(PreparationError) as context:
                prepare_book(BOOK, Path(temp) / "out", "S901", structure_map=structure)
            self.assertIn("不允许跳段或重叠", str(context.exception))

    def test_source_mismatch_is_rejected(self):
        structure = {
            "schema_version": "1.0",
            "source_id": "S900",
            "strategy": "semantic",
            "sections": [
                {"title": "A", "level": 1, "paragraph_start": 1, "paragraph_end": 2},
                {"title": "B", "level": 1, "paragraph_start": 3, "paragraph_end": 4},
            ],
        }
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(PreparationError) as context:
                prepare_book(BOOK, Path(temp) / "out", "S901", structure_map=structure)
            self.assertIn("不一致", str(context.exception))


if __name__ == "__main__":
    unittest.main()
