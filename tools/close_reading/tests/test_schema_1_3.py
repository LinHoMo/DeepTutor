"""schema 1.3：阅读契约与论点性质的契约测试。"""

from __future__ import annotations

import os
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from core import validate_output  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "plain-text" / "asset.json"


def asset_1_3() -> dict:
    data = copy.deepcopy(json.loads(FIXTURE.read_text(encoding="utf-8")))
    data["schema_version"] = "1.3"
    data["metadata"]["reading_contract"] = {
        "scope": "thematic",
        "reading_mode": "fresh",
        "target_chapters": ["C002", "C003", "C004"],
        "target_themes": ["事实与结论", "适用边界", "反证检验"],
        "chapter_disposition_file": "quality/chapter-disposition.json",
        "source_manifest_sha256": "A" * 64,
    }
    data["metadata"]["citation_coverage"] = {
        "chapters_with_text": 3,
        "chapters_cited": 3,
        "cited_ratio": 1.0,
        "uncited_chapters": [],
    }
    for argument in data["core_arguments"]:
        argument["statement_type"] = "原文主张"
    return data


def errors_for(data: dict) -> list[str]:
    return validate_output.validate_document(data)


class Schema13Tests(unittest.TestCase):
    def test_minimal_1_3_is_valid(self):
        self.assertEqual(errors_for(asset_1_3()), [])

    def test_reading_contract_is_required(self):
        data = asset_1_3()
        data["metadata"].pop("reading_contract")
        errors = errors_for(data)
        self.assertTrue(any("reading_contract" in item for item in errors), errors)

    def test_citation_coverage_is_required(self):
        data = asset_1_3()
        data["metadata"].pop("citation_coverage")
        errors = errors_for(data)
        self.assertTrue(any("citation_coverage" in item for item in errors), errors)

    def test_thematic_needs_target_chapters(self):
        data = asset_1_3()
        data["metadata"]["reading_contract"]["target_chapters"] = []
        errors = errors_for(data)
        self.assertTrue(any("target_chapters" in item for item in errors), errors)

    def test_statement_type_is_required(self):
        data = asset_1_3()
        data["core_arguments"][0].pop("statement_type")
        errors = errors_for(data)
        self.assertTrue(any("statement_type" in item for item in errors), errors)

    def test_synthesis_requires_basis_refs(self):
        data = asset_1_3()
        argument = data["core_arguments"][0]
        argument["statement_type"] = "综合归纳"
        argument.pop("basis_refs", None)
        errors = errors_for(data)
        self.assertTrue(any("basis_refs" in item for item in errors), errors)

    def test_synthesis_with_basis_refs_is_valid(self):
        data = asset_1_3()
        argument = data["core_arguments"][0]
        argument["statement_type"] = "综合归纳"
        argument["basis_refs"] = ["S900#C002-P0001"]
        self.assertEqual(errors_for(data), [])

    def test_display_is_optional_and_valid(self):
        data = asset_1_3()
        data["core_arguments"][0]["display"] = {
            "title": "先看事实",
            "summary": "事实可核对，结论是解释。",
            "aliases": ["事实与结论"],
            "tags": ["测试"],
        }
        self.assertEqual(errors_for(data), [])

    def test_display_title_too_long_is_rejected(self):
        data = asset_1_3()
        data["core_arguments"][0]["display"] = {
            "title": "这是一个明显超过十八个字的论点短标题用于测试边界",
            "summary": "一句话摘要。",
        }
        errors = errors_for(data)
        self.assertTrue(any("display.title" in item for item in errors), errors)

    def test_display_key_points_must_have_two_to_four(self):
        data = asset_1_3()
        data["core_arguments"][0]["display"] = {
            "title": "先看事实",
            "summary": "事实可核对，结论是解释。",
            "key_points": ["只有一条"],
        }
        errors = errors_for(data)
        self.assertTrue(any("display.key_points" in item for item in errors), errors)

    def test_cli_reports_1_3(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "asset.json"
            path.write_text(json.dumps(asset_1_3(), ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "core" / "validate_output.py"), str(path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
