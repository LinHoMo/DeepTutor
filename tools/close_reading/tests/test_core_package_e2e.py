"""端到端验证：解包 core zip 后按 SKILL.md 默认路径走完三步。"""

from __future__ import annotations

import os
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "funnelread" / "toolchain" / "export" / "build_core_bundle.py"
BOOK = ROOT / "tests" / "fixtures" / "plain-text" / "book.md"
ASSET = ROOT / "tests" / "fixtures" / "plain-text" / "asset.json"


class CorePackageEndToEndTests(unittest.TestCase):
    def test_default_three_step_path_runs_from_unpacked_zip(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "core.zip"
            build = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                capture_output=True,
                text=True,
                cwd=ROOT,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            unpacked = Path(temp) / "package"
            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                archive.extractall(unpacked)
            self.assertIn("funnelread/toolchain/export/run_checks.py", names)
            self.assertNotIn("tests/", {name.split("/")[0] for name in names})

            shutil.copy2(BOOK, unpacked / "book.md")
            single = unpacked / "results" / "single"
            single.mkdir(parents=True)
            shutil.copy2(ASSET, single / "sample.json")

            prepare = subprocess.run(
                [sys.executable, str(unpacked / "funnelread" / "toolchain" / "core" / "prepare_book.py"), "book.md",
                 "results/extracted/sample", "--source-id", "S900",
                 "--title", "纯文本样本：如何判断一个观点"],
                capture_output=True, text=True, cwd=unpacked,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(prepare.returncode, 0, prepare.stdout + prepare.stderr)

            checks = subprocess.run(
                [sys.executable, str(unpacked / "funnelread" / "toolchain" / "export" / "run_checks.py"),
                 "--results-dir", "results", "--profile", "core"],
                capture_output=True, text=True, cwd=unpacked,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(checks.returncode, 0, checks.stdout + checks.stderr)
            self.assertIn("未找到 tests/", checks.stdout)
            self.assertIn("checks=3/3", checks.stdout)
            summary = json.loads((unpacked / "results" / "quality" / "checks-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["summary"]["failed"], 0)
            self.assertEqual(summary["summary"]["total"], 3)


    def _unpacked_package(self, temp: str) -> Path:
        """打包 → 解包 → 准备夹具书与资产，返回解包根目录。"""
        output = Path(temp) / "core.zip"
        build = subprocess.run(
            [sys.executable, str(BUILDER), "--output", str(output)],
            capture_output=True,
            text=True,
            cwd=ROOT,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        unpacked = Path(temp) / "package"
        with zipfile.ZipFile(output) as archive:
            archive.extractall(unpacked)
        shutil.copy2(BOOK, unpacked / "book.md")
        single = unpacked / "results" / "single"
        single.mkdir(parents=True)
        shutil.copy2(ASSET, single / "sample.json")
        prepare = subprocess.run(
            [sys.executable, str(unpacked / "funnelread" / "toolchain" / "core" / "prepare_book.py"), "book.md",
             "results/extracted/sample", "--source-id", "S900",
             "--title", "纯文本样本：如何判断一个观点"],
            capture_output=True, text=True, cwd=unpacked,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(prepare.returncode, 0, prepare.stdout + prepare.stderr)
        return unpacked

    def _run(self, unpacked: Path, args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, *args],
            cwd=unpacked,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_standard_profile_runs_without_missing_scripts(self):
        """P0-4：默认 standard 档在核心包里必须能跑完，不得因缺脚本而失败。"""
        with tempfile.TemporaryDirectory() as temp:
            unpacked = self._unpacked_package(temp)
            vault = self._run(unpacked, [str(unpacked / "funnelread" / "toolchain" / "render_vault.py"), "--results-dir", "results"])
            self.assertEqual(vault.returncode, 0, vault.stdout + vault.stderr)
            checks = self._run(
                unpacked,
                [str(unpacked / "funnelread" / "toolchain" / "export" / "run_checks.py"), "--results-dir", "results",
                 "--profile", "standard", "--allow-empty-assets"],
            )
            summary = json.loads((unpacked / "results" / "quality" / "checks-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["profile"], "standard")
            missing_script_markers = ("can't open file", "No such file", "ModuleNotFoundError", "FileNotFoundError")
            for item in summary["checks"]:
                if item["ok"]:
                    continue
                blob = "\n".join(item["tail"])
                self.assertFalse(
                    any(marker in blob for marker in missing_script_markers),
                    f"standard 档因缺文件失败：{item['command']}\n{blob}",
                )
            schema_checks = [item for item in summary["checks"] if "render_schema_doc.py" in item["command"]]
            self.assertEqual(len(schema_checks), 1, "standard 档应调用 render_schema_doc.py --check")
            self.assertTrue(schema_checks[0]["ok"], schema_checks[0]["tail"])
            provenance = [item for item in summary["checks"] if "check_evidence_provenance.py" in item["command"]]
            self.assertEqual(len(provenance), 1)
            self.assertTrue(provenance[0]["ok"], provenance[0]["tail"])

    def test_blind_claim_is_degraded_not_passed_in_core_package(self):
        """P0-4：核心包无盲评记录时，blind 声称必须降级并阻断，不能假装通过。"""
        with tempfile.TemporaryDirectory() as temp:
            unpacked = self._unpacked_package(temp)
            asset_path = unpacked / "results" / "single" / "sample.json"
            data = json.loads(asset_path.read_text(encoding="utf-8"))
            data.setdefault("metadata", {})["reader_status"] = "blind"
            asset_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            out = unpacked / "results" / "quality" / "evidence-provenance.json"
            proc = self._run(
                unpacked,
                [str(unpacked / "funnelread" / "toolchain" / "core" / "check_evidence_provenance.py"),
                 "--results-dir", "results", "--output", str(out)],
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("核心包不含盲评记录", proc.stdout)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(report["core_package_degraded"])
            self.assertEqual(report["degradation"]["verdict"], "degraded_fail")
            self.assertEqual(report["summary"]["unverifiable_claims"], 1)
            entry = report["assets"][0]
            self.assertEqual(entry["claimed_evidence_grade"], "external")
            self.assertEqual(entry["evidence_grade"], "engineering")
            self.assertFalse(entry["blind_record"]["pass"])

    def test_no_blind_claim_is_not_applicable_in_core_package(self):
        """未声称盲评的资产不因核心包缺记录而被误判失败。"""
        with tempfile.TemporaryDirectory() as temp:
            unpacked = self._unpacked_package(temp)
            out = unpacked / "results" / "quality" / "evidence-provenance.json"
            proc = self._run(
                unpacked,
                [str(unpacked / "funnelread" / "toolchain" / "core" / "check_evidence_provenance.py"),
                 "--results-dir", "results", "--output", str(out)],
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(report["core_package_degraded"])
            self.assertEqual(report["degradation"]["verdict"], "degraded_not_applicable")
            self.assertEqual(report["summary"]["critical"], 0)


if __name__ == "__main__":
    unittest.main()
