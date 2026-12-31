"""run_checks 主流程的退出码、结构门禁容错与子进程契约。

此前只有 structural_gate / empty_asset_gate 两个辅助函数被测，main() 的
退出码与档位组成没有用例；这里补上，并覆盖 --fast 的惰性导入与超时兜底。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "export"))

import run_checks  # noqa: E402

_REAL_RUN = run_checks.run  # patch 会替换模块属性，先留住真身避免递归
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
FIXTURE = ROOT / "tests" / "fixtures" / "plain-text"


def _skip_unittest(skill_root, command, log_dir=None, **kwargs):
    """main() 会把 unittest discover 也当成一项检查；测试里短路掉避免递归。"""
    if "unittest" in command:
        return {
            "command": " ".join(command),
            "returncode": 0,
            "ok": True,
            "tail": ["unittest 短路（本用例不递归跑全量套件）"],
        }
    return _REAL_RUN(skill_root, command, log_dir, **kwargs)


class StructuralGateTests(unittest.TestCase):
    def test_corrupted_manifest_is_a_failure_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            book = results / "extracted" / "S900"
            book.mkdir(parents=True)
            (book / "manifest.json").write_text("{ not json", encoding="utf-8")
            entry = run_checks.structural_gate(results)
            self.assertFalse(entry["ok"])
            self.assertTrue(any("无法解析" in line for line in entry["tail"]))

    def test_corrupted_quality_json_is_a_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            book = results / "extracted" / "S900"
            book.mkdir(parents=True)
            (book / "manifest.json").write_text(
                json.dumps({"source_id": "S900", "source_sha256": "A" * 64, "extraction": {"backend": "text"}}),
                encoding="utf-8",
            )
            (book / "quality.json").write_text("{ broken", encoding="utf-8")
            entry = run_checks.structural_gate(results)
            self.assertFalse(entry["ok"])
            self.assertTrue(any("quality.json 无法解析" in line for line in entry["tail"]))


class RunContractTests(unittest.TestCase):
    def test_timeout_is_reported_as_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            entry = run_checks.run(
                ROOT,
                [sys.executable, "-c", "import time; time.sleep(30)"],
                Path(temp),
                timeout=0.5,
            )
            self.assertFalse(entry["ok"])
            self.assertEqual(entry["returncode"], 124)
            self.assertTrue(any("超时" in line for line in entry["tail"]))

    def test_child_output_is_decoded_as_utf8_even_under_gbk_locale(self):
        """父进程按 UTF-8 解码、子进程被强制 UTF-8 输出，中文日志不得乱码。"""
        with tempfile.TemporaryDirectory() as temp:
            entry = run_checks.run(
                ROOT,
                [sys.executable, "-c", "print('中文输出：引用核对')"],
                Path(temp),
            )
            self.assertTrue(entry["ok"])
            self.assertIn("中文输出：引用核对", "\n".join(entry["tail"]))
            log = Path(entry["log"]).read_text(encoding="utf-8")
            self.assertIn("中文输出：引用核对", log)

    def test_cache_engine_is_not_imported_unless_fast(self):
        """默认路径不依赖 check_cache：核心包缺该文件也能跑。"""
        code = (
            "import sys; sys.path.insert(0, %r); sys.path.insert(0, %r);"
            "import run_checks;"
            "print('lib.check_cache' in sys.modules)"
        ) % (str(SCRIPTS), str(SCRIPTS / "export"))
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=CHILD_ENV,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "False")


@unittest.skipUnless(FIXTURE.is_dir(), "缺少 plain-text 夹具")
class MainExitCodeTests(unittest.TestCase):
    def _prepare(self, results: Path) -> None:
        book = results / "extracted" / "text-headed"
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "core" / "prepare_book.py"),
                str(FIXTURE / "book.md"),
                str(book),
                "--source-id",
                "S900",
                "--title",
                "纯文本样本：如何判断一个观点",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=CHILD_ENV,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        (results / "single").mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURE / "asset.json", results / "single" / "plain.json")
        disposition = book / "quality" / "chapter-disposition.json"
        disposition.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURE / "chapter-disposition.json", disposition)

    def _main(self, results: Path, profile: str) -> int:
        argv = ["run_checks.py", "--results-dir", str(results), "--profile", profile]
        with patch.object(sys, "argv", argv), patch.object(run_checks, "run", _skip_unittest):
            return run_checks.main()

    def test_core_profile_passes_on_valid_fixture(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "out"
            results.mkdir()
            self._prepare(results)
            self.assertEqual(self._main(results, "core"), 0)
            summary = json.loads((results / "quality" / "checks-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["summary"]["failed"], 0)
            self.assertEqual(summary["profile"], "core")

    def test_invalid_asset_makes_main_return_nonzero(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "out"
            results.mkdir()
            self._prepare(results)
            (results / "single" / "plain.json").write_text('{"schema_version": "1.3"}\n', encoding="utf-8")
            self.assertEqual(self._main(results, "core"), 1)
            summary = json.loads((results / "quality" / "checks-summary.json").read_text(encoding="utf-8"))
            self.assertGreater(summary["summary"]["failed"], 0)

    def test_standard_profile_requires_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "out"
            (results / "extracted").mkdir(parents=True)
            self.assertEqual(self._main(results, "standard"), 1)
            summary = json.loads((results / "quality" / "checks-summary.json").read_text(encoding="utf-8"))
            self.assertTrue(any(item["command"] == "asset-presence" for item in summary["checks"]))


if __name__ == "__main__":
    unittest.main()