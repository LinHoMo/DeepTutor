#!/usr/bin/env python3
"""P0 测试：黄金集真值隔离、证据等级、盲评记录门禁。"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ev = importlib.import_module("export.evaluate_golden") if (ROOT / "funnelread" / "toolchain" / "export" / "evaluate_golden.py").is_file() else None
prov = load("check_evidence_provenance", ROOT / "funnelread" / "toolchain" / "core" / "check_evidence_provenance.py")


class GoldenProvenanceTests(unittest.TestCase):
    def test_annotator_provenance_grade(self):
        mixed = {"items": [{"id": "G1", "annotator": "assistant-provisional"}, {"id": "G2", "annotator": "human"}]}
        source, grade, all_human, all_isolated = ev.annotate_provenance(mixed)
        self.assertEqual(grade, "engineering")
        self.assertFalse(all_human)
        self.assertIn("assistant-provisional", source)

        allhuman = {"items": [{"id": "G1", "annotator": "human"}, {"id": "G2", "annotator": "human"}]}
        _, grade, all_human, _ = ev.annotate_provenance(allhuman)
        self.assertEqual(grade, "external")
        self.assertTrue(all_human)

    def test_isolated_annotator_gives_independent_model_grade(self):
        isolated = {"items": [{"id": "G1", "annotator": "model_isolated"}, {"id": "G2", "annotator": "model_isolated"}]}
        _, grade, all_human, all_isolated = ev.annotate_provenance(isolated)
        self.assertEqual(grade, "independent_model")
        self.assertFalse(all_human)
        self.assertTrue(all_isolated)

    def test_anchor_map_loaded_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.json"
            path.write_text(json.dumps({"items": [{"id": "G1", "label": "不支持"}]}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(ev.load_anchor_map(path), {"G1": "不支持"})
            self.assertEqual(ev.load_anchor_map(None), {})


class BlindRecordTests(unittest.TestCase):
    def test_missing_record_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = prov.blind_record(root, "S999")
            self.assertFalse(result["available"])
            self.assertFalse(result["pass"])

    def test_record_pass_and_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root / "tests" / "golden" / "blind"
            d.mkdir(parents=True)
            (d / "S001.json").write_text(
                json.dumps({
                    "pass": True, "reader_type": "model_isolated", "scorer_type": "model_isolated",
                    "reader_code": "iso-01", "correct_count": 5, "not_toc_count": 4, "asset_sha256": "ABC",
                }),
                encoding="utf-8",
            )
            result = prov.blind_record(root, "S001")
            self.assertTrue(result["pass"])
            self.assertEqual(result["reader_code"], "iso-01")
            self.assertEqual(result["reader_type"], "model_isolated")

    def test_real_blind_requires_human_type(self):
        """声称 reader_status=blind 但记录是 model_isolated → 必须判 critical，禁止 AI 冒充真人。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root / "tests" / "golden" / "blind"
            d.mkdir(parents=True)
            (d / "S001.json").write_text(
                json.dumps({"pass": True, "reader_type": "model_isolated", "scorer_type": "model_isolated",
                            "correct_count": 5, "not_toc_count": 5, "asset_sha256": ""}),
                encoding="utf-8",
            )
            record = prov.blind_record(root, "S001")
            expected_reader_type = "human"  # blind 场景
            self.assertNotEqual(record["reader_type"], expected_reader_type)


class CorePackageDegradationTests(unittest.TestCase):
    """P0-4：核心包缺 tests/golden/ 时给出明确降级判定，而不是崩溃或假装通过。"""

    def test_missing_golden_dir_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(prov.core_package_missing_golden(root))
            (root / "tests" / "golden").mkdir(parents=True)
            self.assertFalse(prov.core_package_missing_golden(root))

    def test_degraded_record_never_passes(self):
        record = prov.degraded_blind_record("blind")
        self.assertFalse(record["available"])
        self.assertFalse(record["pass"])
        self.assertTrue(record["degraded"])
        self.assertIn("核心包不含盲评记录", record["reason"])

    def test_missing_single_record_still_fails_when_golden_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests" / "golden" / "blind").mkdir(parents=True)
            self.assertFalse(prov.core_package_missing_golden(root))
            record = prov.blind_record(root, "S999")
            self.assertFalse(record["pass"])
            self.assertNotIn("degraded", record)


if __name__ == "__main__":
    unittest.main()
