#!/usr/bin/env python3
"""输出契约单一来源的回归测试：JSON 是唯一真源，文档与校验器都必须跟随。"""

import os
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from core import validate_output  # noqa: E402
from lib import schema  # noqa: E402

SCHEMA_FILE = ROOT / "references" / "output-schema.json"
DOC_FILE = ROOT / "references" / "output-schema.md"


class SingleSourceTests(unittest.TestCase):
    def test_validator_constants_come_from_json(self):
        payload = schema.load_schema()
        self.assertEqual(validate_output.STATUSES, set(payload["enums"]["extraction_status"]))
        self.assertEqual(validate_output.TEXT_TYPES, set(payload["enums"]["text_type"]))
        self.assertEqual(validate_output.BASES, set(payload["enums"]["action_basis"]))
        self.assertEqual(validate_output.LIMITATION_TYPES, set(payload["enums"]["limitation_type"]))
        self.assertEqual(validate_output.RELATIONSHIP_TYPES, set(payload["enums"]["relationship_type"]))
        self.assertEqual(validate_output.CONFIDENCES, set(payload["enums"]["confidence"]))
        self.assertEqual(validate_output.EVIDENCE_TYPES, set(payload["enums"]["evidence_type"]))
        self.assertEqual(
            validate_output.CONSENSUS_INDEPENDENCE, set(payload["enums"]["consensus_independence"])
        )
        self.assertEqual(validate_output.ACCEPTED_SCHEMA_VERSIONS, payload["accepted_schema_versions"])

    def test_patterns_come_from_json(self):
        payload = schema.load_schema()
        self.assertEqual(validate_output.SOURCE_REF_PATTERN.pattern, payload["patterns"]["source_ref"])
        self.assertEqual(validate_output.SOURCE_ID_PATTERN.pattern, payload["patterns"]["source_id"])
        self.assertEqual(validate_output.ARGUMENT_ID_PATTERN.pattern, payload["patterns"]["argument_id"])

    def test_new_enum_value_takes_effect_without_touching_code(self):
        """改 JSON 即改契约：临时加一个 basis 取值，校验器应立刻接受。"""
        payload = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        payload["enums"]["action_basis"].append("测试新增取值")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "schema.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            schema.load_schema.cache_clear()
            values = schema.enum("action_basis", str(path))
            self.assertIn("测试新增取值", values)
        schema.load_schema.cache_clear()

    def test_required_groups_are_enforced(self):
        """必填键组来自 JSON：删掉 JSON 里的要求，校验器就不该再报该键。"""
        payload = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        payload["required_keys"]["metadata"] = ["title", "source_ids", "extraction_status", "missing_information"]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "schema.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            keys = schema.required_keys("metadata", str(path))
            self.assertNotIn("text_type", keys)
        schema.load_schema.cache_clear()


class DocSyncTests(unittest.TestCase):
    def test_doc_matches_generated_block(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "render_schema_doc.py"), "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_enum_value_appears_in_doc(self):
        payload = schema.load_schema()
        doc = DOC_FILE.read_text(encoding="utf-8")
        missing = [
            f"{name}:{value}"
            for name, values in payload["enums"].items()
            for value in values
            if f"`{value}`" not in doc
        ]
        self.assertEqual(missing, [], f"文档缺少枚举取值：{missing}")

    def test_doc_block_has_one_row_per_enum_group(self):
        payload = schema.load_schema()
        block = DOC_FILE.read_text(encoding="utf-8").split("<!-- BEGIN:SCHEMA-BLOCK", 1)[1]
        for name in payload["enums"]:
            values = payload["enums"][name]
            self.assertIn(f"`{values[0]}`", block, f"枚举组 {name} 的首个取值未出现在生成段")


if __name__ == "__main__":
    unittest.main()
