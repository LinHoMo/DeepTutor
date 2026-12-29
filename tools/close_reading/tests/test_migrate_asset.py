"""migrate_asset.py：1.0 → 1.1 迁移的测试。"""

from __future__ import annotations

import os
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from export import migrate_asset  # noqa: E402


def asset_1_0():
    return {
        "schema_version": "1.0",
        "mode": "single",
        "metadata": {
            "title": "测试",
            "source_ids": ["S001"],
            "text_type": "book",
            "extraction_status": "complete",
            "missing_information": [],
        },
        "core_topic": {"question": "q", "conclusion": "c", "source_refs": ["S001#C001-P0001"]},
        "logic_framework": [],
        "audience": {"target_readers": [], "problems_solved": []},
        "core_arguments": [
            {"argument": "a", "evidence": [], "source_refs": ["S001#C001-P0001"], "confidence": "中", "evidence_type": "推理"}
        ],
        "key_concepts": [],
        "action_guide": [
            {"step": 1, "action": "x", "basis": "原文方法", "prerequisites": [], "notes": [], "source_refs": ["S001#C001-P0001"]}
        ],
        "ai_usage": {"applicable_scenarios": [], "prerequisites": [], "reasoning_boundaries": [], "complementary_contexts": []},
        "application_boundary": {"assumptions": [], "applicable_contexts": [], "excluded_contexts": [], "source_refs": []},
        "limitations": [],
        "interpretations": [],
    }


class MigrateTest(unittest.TestCase):
    def test_bumps_version_and_backfills_argument_id(self):
        data = asset_1_0()
        result = migrate_asset.migrate(data)
        self.assertEqual(result["data"]["schema_version"], "1.1")
        self.assertEqual(result["data"]["core_arguments"][0]["argument_id"], "S001-A01")
        self.assertEqual(len(result["changes"]), 2)

    def test_idempotent(self):
        data = migrate_asset.migrate(asset_1_0())["data"]
        again = migrate_asset.migrate(json.loads(json.dumps(data)))
        self.assertEqual(again["changes"], [])

    def test_migrated_asset_passes_validator(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asset.json"
            path.write_text(json.dumps(asset_1_0(), ensure_ascii=False), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "migrate_asset.py"), str(path), "--in-place"],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            check = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "core" / "validate_output.py"), str(path)],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)


if __name__ == "__main__":
    unittest.main()
