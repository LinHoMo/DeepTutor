#!/usr/bin/env python3

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))
from core.validate_output import validate_document  # noqa: E402

ASSET = ROOT / "tests" / "fixtures" / "plain-text" / "asset.json"


def specimen_1_2() -> dict:
    """从现役 1.3 夹具派生 1.2 样本：旧标准只作为迁移测试输入，不再单独维护夹具。"""
    data = json.loads(ASSET.read_text(encoding="utf-8"))
    data["schema_version"] = "1.2"
    for key in ("reading_contract", "citation_coverage", "reader_status", "coverage_mode", "asset_version"):
        data["metadata"].pop(key, None)
    for argument in data["core_arguments"]:
        for key in ("statement_type", "basis_refs", "display"):
            argument.pop(key, None)
    return data


class Schema12Tests(unittest.TestCase):
    def setUp(self):
        self.data = specimen_1_2()

    def test_fixture_is_valid_12(self):
        self.assertEqual(self.data["schema_version"], "1.2")
        self.assertEqual(validate_document(copy.deepcopy(self.data)), [])

    def test_theme_tree_is_required_for_complete_single(self):
        data = copy.deepcopy(self.data)
        data.pop("theme_tree")
        errors = validate_document(data)
        self.assertTrue(any("theme_tree is required" in error for error in errors), errors)

    def test_every_argument_needs_section_path(self):
        data = copy.deepcopy(self.data)
        data["core_arguments"][0].pop("section_path")
        errors = validate_document(data)
        self.assertTrue(any("section_path" in error for error in errors), errors)

    def test_high_confidence_needs_two_distinct_refs(self):
        data = copy.deepcopy(self.data)
        data["core_arguments"][0]["confidence"] = "高"
        data["core_arguments"][0]["source_refs"] = ["S900#C002-P0001"]
        errors = validate_document(data)
        self.assertTrue(any("confidence=高" in error for error in errors), errors)

    def test_theme_must_reference_known_argument(self):
        data = copy.deepcopy(self.data)
        data["theme_tree"][0]["argument_ids"].append("S900-A99")
        errors = validate_document(data)
        self.assertTrue(any("unknown argument" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
