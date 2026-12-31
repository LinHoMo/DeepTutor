"""文档与代码不脱节：能力地图、工具登记、文档指针的一致性。

CAPABILITIES.md 声称的每个工具都必须真实存在且可运行；toolchain_entry 登记的
每个工具都必须能在能力地图里找到归属。否则"能力地图"就是又一份会过期的散文。
"""

import re
import unittest
from pathlib import Path

from funnelread.toolchain_entry import TOOLS

REPO = Path(__file__).resolve().parents[1]
CAPABILITIES = REPO / "CAPABILITIES.md"
README = REPO / "README.md"
ROADMAP = REPO / "ROADMAP.md"


class CapabilityMapTests(unittest.TestCase):
    def setUp(self):
        self.text = CAPABILITIES.read_text(encoding="utf-8")

    def test_every_registered_tool_is_documented(self):
        """工具登记表里的每个工具都要在能力地图里出现（用 tool run <name> 或裸名）。"""
        missing = []
        for name in TOOLS:
            if f"tool run {name}" in self.text or f"`{name}`" in self.text:
                continue
            missing.append(name)
        self.assertEqual(missing, [], f"能力地图未登记: {missing}")

    def test_every_documented_tool_command_exists(self):
        """能力地图里出现的 tool run <name> 必须是真实登记的工具。"""
        referenced = set(re.findall(r"tool run ([a-z0-9-]+)", self.text))
        unknown = sorted(referenced - set(TOOLS))
        self.assertEqual(unknown, [], f"文档引用了未登记工具: {unknown}")

    def test_capability_groups_are_complete(self):
        """每个登记工具都要有分组，且分组在能力地图里出现。"""
        groups = {g for _rel, g, _d in TOOLS.values()}
        for group in groups:
            self.assertIn(group, self.text, f"分组 {group} 未在能力地图出现")

    def test_docs_cross_link(self):
        """关键文档互相可达，避免孤岛。"""
        readme = README.read_text(encoding="utf-8")
        for name in ("CHARTER.md", "ARCHITECTURE.md", "CAPABILITIES.md", "MIGRATION.md"):
            self.assertIn(name, readme, f"README 未链接 {name}")
        roadmap = ROADMAP.read_text(encoding="utf-8")
        self.assertIn("CAPABILITIES.md", roadmap)
        self.assertIn("MIGRATION.md", roadmap)

    def test_capabilities_states_no_contradictory_claims(self):
        """能力地图不得声称已删的能力（防文档漂移）。"""
        for removed in ("enrich_assets", "scripts/"):
            self.assertNotIn(removed, self.text, f"能力地图仍引用已移除的 {removed}")


class ToolEntryTests(unittest.TestCase):
    def test_every_tool_file_exists(self):
        from funnelread.toolchain_entry import TOOLCHAIN

        missing = [name for name, (rel, _g, _d) in TOOLS.items()
                   if not (TOOLCHAIN / rel).is_file()]
        self.assertEqual(missing, [], f"登记了不存在的工具: {missing}")

    def test_tool_names_are_unique_and_dashed(self):
        for name in TOOLS:
            self.assertRegex(name, r"^[a-z0-9][a-z0-9-]*$", name)


if __name__ == "__main__":
    unittest.main()
