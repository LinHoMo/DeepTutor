"""版本号单源校验：SKILL.md 的 version 与 pyproject.toml 必须一致。"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # 子进程输出统一 UTF-8，父进程按 UTF-8 解码


sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))


def skill_version() -> str:
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    match = re.search(r"^version:\s*(\S+)\s*$", text, re.M)
    if not match:
        raise AssertionError("SKILL.md 缺少 version 字段")
    return match.group(1)


def project_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    if not match:
        raise AssertionError("pyproject.toml 缺少 version")
    return match.group(1)


class VersionSyncTests(unittest.TestCase):
    def test_skill_and_project_versions_match(self):
        self.assertEqual(skill_version(), project_version())

    def test_version_is_semver_like(self):
        self.assertRegex(skill_version(), r"^\d+\.\d+\.\d+$")

    def test_readme_version_statements_match_sources(self):
        """README 正文版本陈述与状态块版本都必须与权威版本一致。"""
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        body = re.search(r"当前版本 `([0-9.]+)`", text)
        status = re.search(r"- 版本：([0-9.]+)", text)
        self.assertIsNotNone(body, "README 缺少正文版本陈述")
        self.assertIsNotNone(status, "README 状态块缺少版本")
        expected = skill_version()
        self.assertEqual(body.group(1), expected)
        self.assertEqual(status.group(1), expected)
        self.assertEqual(body.group(1), project_version())
        self.assertEqual(status.group(1), project_version())

    def test_readme_status_block_is_current(self):
        """P3-1：README 的状态块必须与代码配置一致，防止手写数字漂移。"""
        import subprocess

        proc = subprocess.run(
            [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "render_status_doc.py"), "--check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=CHILD_ENV,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
