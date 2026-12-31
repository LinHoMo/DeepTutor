#!/usr/bin/env python3

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"
SKILL = ROOT / "SKILL.md"


class SkillBudgetTests(unittest.TestCase):
    def test_skill_md_stays_thin(self):
        self.assertLessEqual(len(SKILL.read_text(encoding="utf-8").splitlines()), 150)

    def test_core_entry_scripts_within_budget(self):
        entries = [path for path in (SCRIPTS / "core").glob("*.py") if path.name != "__init__.py"]
        # 0.11.0 新增资产质量/报告一致性/最佳指针/择优四个检查；0.12.0 新增阅读契约；
        # 0.13.0 新增证据来源核对（P0-1）；0.15.1 新增多书派生绑定；上限从 18 调到 19。
        self.assertLessEqual(len(entries), 19, [path.name for path in entries])

    def test_default_path_is_three_commands(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn("--profile core", text)
        self.assertIn("python -m funnelread", text)
        self.assertIn("tool run", text)
        self.assertIn("四条硬规则", text)


class CliSurfaceTests(unittest.TestCase):
    def test_representative_help_is_usable(self):
        for sub, name in (
            ("core", "prepare_book"), ("export", "run_checks"), ("core", "validate_output"),
            ("ingest", "extract_pdf"), ("export", "pipeline"), ("export", "build_pack"), ("export", "ask"),
        ):
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / sub / f"{name}.py"), "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stdout}{proc.stderr}")
            self.assertNotIn("Traceback", proc.stdout + proc.stderr)
            self.assertIn("usage", (proc.stdout + proc.stderr).lower())

    def test_no_hardcoded_absolute_paths(self):
        suffixes = {".py", ".md", ".json", ".toml", ".yml", ".yaml"}
        roots = [SCRIPTS, ROOT / "references", ROOT / "tests", ROOT / ".github"]
        needles = ("C:" + "\\Users", "/Users" + "/", "/home" + "/")
        offenders = []
        for root in roots:
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix not in suffixes:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                for needle in needles:
                    if needle in text:
                        offenders.append(f"{path.relative_to(ROOT)}: {needle}")
        for name in ("SKILL.md", "README.md", "pyproject.toml"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for needle in needles:
                if needle in text:
                    offenders.append(f"{name}: {needle}")
        self.assertEqual(offenders, [], offenders)


if __name__ == "__main__":
    unittest.main()
