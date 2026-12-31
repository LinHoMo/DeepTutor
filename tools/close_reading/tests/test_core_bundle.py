#!/usr/bin/env python3

import os
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "funnelread" / "toolchain" / "export" / "build_core_bundle.py"


class CoreBundleTests(unittest.TestCase):
    def test_whitelist_covers_all_core_and_lib_modules(self):
        """core/ 与 lib/ 下所有 .py 必须被白名单覆盖或显式排除（附理由）。"""
        whitelist = json.loads((ROOT / "core-package.json").read_text(encoding="utf-8"))
        import glob as globmod

        included = set()
        for pattern in whitelist["include"]:
            included.update(
                Path(p).resolve().relative_to(ROOT).as_posix()
                for p in globmod.glob(str(ROOT / pattern), recursive=True)
            )
        excluded = set(whitelist.get("exclude") or [])
        reasons = whitelist.get("exclude_reason") or {}
        for name in excluded:
            self.assertIn(name, reasons, f"{name} 被排除但没有写明理由")
            self.assertNotIn(name, included, f"{name} 既被排除又在 include 里")
        for folder in ("core", "lib"):
            for path in (ROOT / "funnelread" / "toolchain" / folder).glob("*.py"):
                rel = path.relative_to(ROOT).as_posix()
                self.assertTrue(
                    rel in included or rel in excluded,
                    f"{path.name} 未进核心包白名单，也未显式排除",
                )

    def test_dangerous_one_off_migration_not_shipped(self):
        """P0-1：写死反证映射的一次性迁移脚本不得随核心包分发。"""
        whitelist = json.loads((ROOT / "core-package.json").read_text(encoding="utf-8"))
        self.assertNotIn("funnelread/toolchain/core/*.py", whitelist["include"], "通配会把被排除的脚本重新带进来")

    def test_standard_profile_scripts_are_whitelisted(self):
        """P0-4：默认 standard 档调用的脚本必须都在白名单里（含 render_schema_doc）。"""
        whitelist = json.loads((ROOT / "core-package.json").read_text(encoding="utf-8"))
        for required in (
            "funnelread/toolchain/export/run_checks.py",
            "funnelread/toolchain/export/render_schema_doc.py",
            "references/output-schema.md",
            "references/output-schema.json",
            "funnelread/toolchain/core/check_evidence_provenance.py",
        ):
            self.assertIn(required, whitelist["include"])

    def test_core_bundle_contains_core_not_ingest(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "core.zip"
            proc = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(output.is_file())
            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                metadata = archive.read("CORE-PACKAGE.json").decode("utf-8")
                skill_text = archive.read("SKILL.md").decode("utf-8")
            linked_refs = set(re.findall(r"references/[A-Za-z0-9_-]+\.md", skill_text))
            self.assertEqual(sorted(linked_refs - names), [], "SKILL.md 引用了未打包的参考文件")
            self.assertIn("SKILL.md", names)
            self.assertIn("funnelread/toolchain/core/prepare_book.py", names)
            self.assertIn("funnelread/toolchain/lib/briefs.py", names)
            self.assertIn("funnelread/toolchain/export/run_checks.py", names)
            self.assertIn("funnelread/toolchain/export/render_schema_doc.py", names)
            self.assertIn("funnelread/toolchain/lib/source_registry.py", names)
            self.assertNotIn("funnelread/toolchain/core/enrich_assets.py", names)
            self.assertIn("references/ingestion.md", names)
            self.assertIn("references/visual-review.md", names)
            self.assertIn("references/comparison.md", names)
            self.assertIn("references/release-checklist.md", names)
            self.assertNotIn("funnelread/toolchain/ingest/extract_pdf.py", names)
            self.assertNotIn("funnelread/toolchain/run_checks.py", names)
            self.assertFalse(any(name.startswith("packs/") for name in names))
            self.assertFalse(any(name.startswith("tests/") for name in names))
            self.assertFalse(any(name.startswith("project/") for name in names))

            package = json.loads(metadata)
            self.assertEqual(package["file_count"], len(names) - 1)
            excluded = set(json.loads((ROOT / "core-package.json").read_text(encoding="utf-8")).get("exclude") or [])
            for directory in ("funnelread/toolchain/core", "funnelread/toolchain/lib"):
                expected = {
                    path.relative_to(ROOT).as_posix()
                    for path in (ROOT / directory).glob("*.py")
                    if path.is_file() and path.relative_to(ROOT).as_posix() not in excluded
                }
                missing = sorted(expected - names)
                self.assertEqual(missing, [], f"{directory} 有文件未进入核心包：{missing}")
            self.assertEqual(sorted(excluded & names), [], "被排除的脚本仍出现在核心包里")


if __name__ == "__main__":
    unittest.main()
