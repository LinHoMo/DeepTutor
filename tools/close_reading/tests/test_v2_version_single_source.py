"""版本号单源：pyproject.toml 是唯一真源，其余全部读取或校验。

历史上版本号在 pyproject / SKILL.md / funnelread/__init__.py 各写一遍，
改一处漏一处。本测试锁死"只有一个数字"。
"""

import re
import unittest
from pathlib import Path

import funnelread

REPO = Path(__file__).resolve().parents[1]


def _pyproject_version() -> str:
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    assert match, "pyproject.toml 缺少 version"
    return match.group(1)


def _skill_version() -> str:
    text = (REPO / "SKILL.md").read_text(encoding="utf-8")
    match = re.search(r"^version:\s*(\S+)\s*$", text, re.M)
    assert match, "SKILL.md 缺少 version 字段"
    return match.group(1)


class VersionSingleSourceTests(unittest.TestCase):
    def test_package_version_is_read_from_pyproject(self):
        self.assertEqual(funnelread.__version__, _pyproject_version())

    def test_skill_version_matches(self):
        self.assertEqual(_skill_version(), _pyproject_version())

    def test_architecture_version_is_declared(self):
        self.assertRegex(funnelread.ARCH_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(int(funnelread.ARCH_VERSION.split(".")[0]), 2)

    def test_no_hardcoded_version_literals_in_package(self):
        """包内不得再出现第二个版本字面量（只允许读取 pyproject）。"""
        pattern = re.compile(r'__version__\s*=\s*"\d+\.\d+\.\d+"')
        offenders = []
        for path in (REPO / "funnelread").rglob("*.py"):
            if "toolchain" in path.parts:
                continue  # 收编的 0.x 引擎自带历史版本字符串，不参与产品版本
            if pattern.search(path.read_text(encoding="utf-8")):
                offenders.append(path.relative_to(REPO).as_posix())
        self.assertEqual(offenders, [], offenders)


if __name__ == "__main__":
    unittest.main()
