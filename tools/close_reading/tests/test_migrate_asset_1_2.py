"""migrate_asset.py：1.1 → 1.2 迁移测试。"""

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

FIXTURE = ROOT / "tests" / "fixtures" / "plain-text" / "asset.json"


def asset_1_1() -> dict:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["schema_version"] = "1.1"
    data.pop("theme_tree")
    for argument in data["core_arguments"]:
        argument.pop("section_path", None)
        argument.pop("confidence_basis", None)
    return data


def theme_map() -> dict:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    paths = {argument["argument_id"]: argument["section_path"] for argument in data["core_arguments"]}
    return {
        "schema_version": "1.0",
        "source_id": "S900",
        "themes": [
            {"theme": "事实与结论", "summary": "先区分事实与解释。", "argument_ids": ["S900-A01", "S900-A02"]},
            {"theme": "适用边界", "summary": "先问条件是否成立。", "argument_ids": ["S900-A03"]},
            {"theme": "反证检验", "summary": "主动寻找反证。", "argument_ids": ["S900-A04"]},
        ],
        "section_paths": paths,
    }


class Migrate12Test(unittest.TestCase):
    def test_adds_theme_tree_paths_and_basis(self):
        result = migrate_asset.migrate_to_1_2(asset_1_1(), theme_map())
        data = result["data"]
        self.assertEqual(data["schema_version"], "1.2")
        self.assertEqual(len(data["theme_tree"]), 3)
        self.assertEqual(
            sorted(item for theme in data["theme_tree"] for item in theme["argument_ids"]),
            ["S900-A01", "S900-A02", "S900-A03", "S900-A04"],
        )
        self.assertEqual(data["core_arguments"][0]["section_path"], ["纯文本样本：如何判断一个观点", "第一章 先看事实"])
        self.assertTrue(data["core_arguments"][0]["confidence_basis"])
        self.assertTrue(data["theme_tree"][0]["source_refs"])
        self.assertTrue(data["theme_tree"][0]["chapter_ids"])

    def test_cli_migrates_and_validator_accepts(self):
        with tempfile.TemporaryDirectory() as temp:
            asset_path = Path(temp) / "asset.json"
            map_path = Path(temp) / "theme-map.json"
            asset_path.write_text(json.dumps(asset_1_1(), ensure_ascii=False), encoding="utf-8")
            map_path.write_text(json.dumps(theme_map(), ensure_ascii=False), encoding="utf-8")
            migrated = Path(temp) / "asset-1.2.json"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "migrate_asset.py"), str(asset_path),
                 "--to", "1.2", "--theme-map", str(map_path), "--output", str(migrated)],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            check = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "core" / "validate_output.py"), str(migrated)],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_missing_map_writes_template_and_exits_2(self):
        with tempfile.TemporaryDirectory() as temp:
            asset_path = Path(temp) / "asset.json"
            asset_path.write_text(json.dumps(asset_1_1(), ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "migrate_asset.py"), str(asset_path), "--to", "1.2"],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            template_path = asset_path.with_name("asset.theme-map.template.json")
            self.assertTrue(template_path.is_file())
            template = json.loads(template_path.read_text(encoding="utf-8"))
            self.assertEqual(template["themes"], [])
            self.assertEqual(len(template["arguments"]), 4)
            self.assertIsNone(template["arguments"][0]["section_path"])

    def test_map_must_cover_every_argument(self):
        mapping = theme_map()
        mapping["themes"] = mapping["themes"][:2]
        with self.assertRaises(migrate_asset.MigrationError):
            migrate_asset.migrate_to_1_2(asset_1_1(), mapping)

    def test_high_confidence_with_one_ref_is_rejected(self):
        data = asset_1_1()
        data["core_arguments"][0]["confidence"] = "高"
        data["core_arguments"][0]["source_refs"] = ["S900#C002-P0001"]
        with self.assertRaises(migrate_asset.MigrationError):
            migrate_asset.migrate_to_1_2(data, theme_map())

    def test_cli_does_not_downgrade_1_2(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "asset.json"
            path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "migrate_asset.py"), str(path), "--in-place"],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["schema_version"], "1.3")

    def test_1_0_template_gets_generated_argument_ids(self):
        data = asset_1_1()
        data["schema_version"] = "1.0"
        for argument in data["core_arguments"]:
            argument.pop("argument_id", None)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "asset.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "migrate_asset.py"), str(path), "--to", "1.2"],
                capture_output=True, text=True, cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            template = json.loads((Path(temp) / "asset.theme-map.template.json").read_text(encoding="utf-8"))
            self.assertEqual([item["argument_id"] for item in template["arguments"]], ["S900-A01", "S900-A02", "S900-A03", "S900-A04"])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["schema_version"], "1.0")


if __name__ == "__main__":
    unittest.main()
