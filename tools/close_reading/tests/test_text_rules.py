#!/usr/bin/env python3
"""文本纠正类脚本的回归测试：规则断言与页脚页码判定都必须"可失败"。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"


def run_script(name: str, *args: str) -> subprocess.CompletedProcess:
    """子进程按 UTF-8 输出，父进程必须显式按 UTF-8 解码。

    只给 text=True 时父进程按 locale（中文 Windows 是 GBK）解码，子进程继承
    PYTHONIOENCODING=utf-8 就会在 subprocess 的读取线程里抛 UnicodeDecodeError，
    stdout 变成 None，断言消息里的 stdout + stderr 再抛 TypeError。
    """
    return subprocess.run(
        [sys.executable, str(SCRIPTS / name), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


class ApplyTextRulesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, name: str, content: str) -> Path:
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_matching_count_replaces_and_writes(self):
        source = self._write("content.md", "年人市，钱好赚；人市之后人市。")
        rules = self._write(
            "rules.json",
            json.dumps({"rules": [{"from": "人市", "to": "入市", "expected": 3, "reason": "test"}]}, ensure_ascii=False),
        )
        result = run_script(
            "ingest/apply_text_rules.py",
            "--input", str(source),
            "--rules", str(rules),
            "--report", str(self.root / "report.json"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(source.read_text(encoding="utf-8").count("人市"), 0)
        self.assertEqual(source.read_text(encoding="utf-8").count("入市"), 3)

    def test_count_mismatch_aborts_without_writing(self):
        original = "年人市，钱好赚。"
        source = self._write("content.md", original)
        rules = self._write(
            "rules.json",
            json.dumps({"rules": [{"from": "人市", "to": "入市", "expected": 5, "reason": "test"}]}, ensure_ascii=False),
        )
        result = run_script(
            "ingest/apply_text_rules.py",
            "--input", str(source),
            "--rules", str(rules),
            "--report", str(self.root / "report.json"),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(source.read_text(encoding="utf-8"), original)
        self.assertIn("期望", result.stdout)


class StripFooterNoiseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _content(self) -> Path:
        body = (
            "市场一致向上的力量很容 097\n"
            "<!-- Page 120 -->\n"
            "易把价格推到极高的高度。\n"
            "虽然 2008\n"
            "<!-- Page 144 -->\n"
            "年的金融危机影响深远。\n"
        )
        path = self.root / "content.md"
        path.write_text(body, encoding="utf-8")
        return path

    def test_removes_footer_number_and_keeps_year(self):
        path = self._content()
        result = run_script(
            "ingest/strip_footer_noise.py",
            str(path),
            "--output", str(self.root / "report.json"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("097", text)
        self.assertIn("很容\n<!-- Page 120 -->", text)
        self.assertIn("虽然 2008", text)
        report = json.loads((self.root / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["removed_count"], 1)

    def test_dry_run_keeps_file_untouched(self):
        path = self._content()
        result = run_script(
            "ingest/strip_footer_noise.py",
            str(path),
            "--output", str(self.root / "report.json"),
            "--dry-run",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("097", path.read_text(encoding="utf-8"))


class SubprocessEncodingContractTests(unittest.TestCase):
    """子进程 UTF-8 + 父进程 locale 解码 = stdout 变 None，这条路径必须被守住。"""

    def test_child_utf8_chinese_output_survives(self):
        result = run_script("ingest/extract_pdf.py", "--help")
        self.assertEqual(result.returncode, 0, f"{result.stdout}{result.stderr}")
        self.assertIsNotNone(result.stdout)
        self.assertIsNotNone(result.stderr)
        self.assertIn("后端", result.stdout + result.stderr)

    def test_lf_products_are_byte_stable(self):
        # 产物统一 LF：Windows 上写 CRLF 会让跨平台 sha256 漂移
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "content.md"
            path.write_text("甲\n乙\n", encoding="utf-8", newline="\n")
            result = run_script(
                "ingest/reflow_wrapped_text.py",
                str(path),
                str(Path(tmp) / "out.md"),
            )
            self.assertEqual(result.returncode, 0, f"{result.stdout}{result.stderr}")
            self.assertNotIn(b"\r\n", (Path(tmp) / "out.md").read_bytes())


if __name__ == "__main__":
    unittest.main()
