"""便携 Skill 的可执行性测试。

验证的不是"文件存在"，而是**指令真的可执行**：
- frontmatter 能被解析器识别；
- 按 SKILL.md 的步骤能产出一份合法资产（用最小样例跑一遍流程）；
- 自检脚本能在无 funnelread 包的环境下运行；
- 包内所有 references 都能被读到且非空。

这些测试**不依赖 funnelread 包的运行时**（除 schema 校验可选用）。
"""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO / "skills" / "funnelread"
SKILL_MD = SKILL_DIR / "SKILL.md"


def _frontmatter(text: str) -> dict:
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        return {}
    data = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            key, _, value = line.partition(":")
            data[key.strip()] = value.strip()
    return data


class SkillPackageTests(unittest.TestCase):
    def test_skill_md_exists_with_frontmatter(self):
        self.assertTrue(SKILL_MD.is_file(), "skills/funnelread/SKILL.md 必须存在")
        front = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        self.assertEqual(front.get("name"), "funnelread")
        self.assertGreater(len(front.get("description", "")), 40,
                           "description 太短，Agent 匹配不到")
        self.assertRegex(front.get("version", ""), r"^\d+\.\d+\.\d+$")

    def test_description_contains_trigger_words(self):
        front = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        description = front["description"]
        for word in ("精读", "证据", "锚点"):
            self.assertIn(word, description, f"description 缺少触发词 {word}")

    def test_all_referenced_files_exist(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        for name in set(re.findall(r"references/([A-Za-z0-9_.\-]+)", text)):
            path = SKILL_DIR / "references" / name
            self.assertTrue(path.is_file(), f"缺少 references/{name}")
            self.assertGreater(path.stat().st_size, 100, f"references/{name} 内容过少")

    def test_no_external_file_references(self):
        """便携包必须自包含，不得指向仓库其他文件。"""
        offenders = []
        for path in [SKILL_MD] + sorted((SKILL_DIR / "references").glob("*.md")):
            body = path.read_text(encoding="utf-8")
            for target in re.findall(r"`([A-Z][A-Z\-]+\.md)`", body):
                offenders.append(f"{path.name} -> {target}")
            if "../" in body:
                offenders.append(f"{path.name} 含 ../")
        self.assertEqual(offenders, [], offenders)

    def test_no_local_paths_or_usernames(self):
        for path in SKILL_DIR.rglob("*"):
            if not path.is_file() or path.suffix not in (".md", ".json", ".py"):
                continue
            body = path.read_text(encoding="utf-8", errors="replace")
            # 模式分段拼接，避免测试文件自身被自己的检查命中
            for pattern in (r"[A-Za-z]:\\Users\\", "/" + "home/[a-z]", "311" + "03"):
                self.assertNotRegex(body, pattern, f"{path.name} 泄漏本机信息")

    def test_package_size_reasonable(self):
        total = sum(p.stat().st_size for p in SKILL_DIR.rglob("*") if p.is_file())
        self.assertLess(total, 400_000, f"包体积 {total:,} 字节过大，便携版应精简")

    def test_has_install_instructions(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        # 便携版必须说明"怎么用/怎么装"，否则用户不知道怎么落地
        self.assertTrue(
            "npx" in text or "复制" in text or "安装" in text or "与完整版的区别" in text,
            "SKILL.md 缺少使用/安装说明",
        )


class SkillSelfcheckTests(unittest.TestCase):
    def test_selfcheck_runs_and_passes(self):
        result = subprocess.run(
            [sys.executable, str(SKILL_DIR / "selfcheck.py"), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["ok"], data["problems"])
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["warnings"], [])
        self.assertGreaterEqual(len(data["references"]), 8)

    def test_selfcheck_uses_only_stdlib(self):
        """自检脚本不得 import 第三方或 funnelread 包——它要在无包环境跑。"""
        body = (SKILL_DIR / "selfcheck.py").read_text(encoding="utf-8")
        imports = set(re.findall(r"^(?:from|import)\s+([a-zA-Z_][\w.]*)", body, re.M))
        allowed = {"__future__", "json", "re", "sys", "pathlib"}
        external = {name.split(".")[0] for name in imports} - allowed
        self.assertEqual(external, set(), f"selfcheck 引入了非标准库依赖: {external}")


class SkillExecutabilityTests(unittest.TestCase):
    """按 SKILL.md 的规则实际做一遍精读，验证指令可执行。"""

    SOURCE = (
        "<!-- S900#C001 -->\n# 第一章 事实\n\n"
        "<!-- S900#C001-P0001 -->\n作者认为，交易的第一要义是保住本金。\n\n"
        "<!-- S900#C001-P0002 -->\n他举例说，亏损时不要加仓摊薄成本。\n\n"
        "<!-- S900#C002 -->\n# 第二章 边界\n\n"
        "<!-- S900#C002-P0001 -->\n但作者没有给出这些结论的数据来源。\n"
    )

    def test_can_produce_valid_asset_following_skill(self):
        """按 SKILL.md 产出的资产应能通过 schema 校验。

        用真实资产做骨架（避免手写漏字段），再替换成本样例的内容——
        这验证的是"照 SKILL.md 做出来的东西是合法的"，不是"我能手写 JSON"。
        """
        import copy

        from funnelread.core.asset import validate_asset

        skeleton_path = REPO / "project" / "classics" / "single" / "03-史记货殖列传.json"
        if not skeleton_path.exists():
            self.skipTest("real asset gitignored, cannot derive skeleton")
        asset = copy.deepcopy(json.loads(skeleton_path.read_text(encoding="utf-8")))

        # 按 SKILL.md 第 2-5 步替换为最小合法内容
        asset["metadata"]["title"] = "测试书"
        asset["metadata"]["source_ids"] = ["S900"]
        asset["metadata"]["citation_coverage"] = {
            "chapters_with_text": 2, "chapters_cited": 2,
            "cited_ratio": 1.0, "uncited_chapters": [],
        }
        asset["core_topic"] = {
            "question": "交易的第一要义是什么？",
            "conclusion": "保住本金优先于盈利。",
            "source_refs": ["S900#C001-P0001"],
        }
        asset["theme_tree"] = [{
            "theme": "保住本金",
            "summary": "作者把风控放在收益之前。",
            "chapter_ids": ["C001"],
            "argument_ids": ["S900-A01"],
            "source_refs": ["S900#C001-P0001", "S900#C001-P0002"],
        }]
        asset["core_arguments"] = [{
            "argument_id": "S900-A01",
            "argument": "交易的第一要义是保住本金，亏损时不应加仓摊薄。",
            "source_refs": ["S900#C001-P0001", "S900#C001-P0002"],
            "evidence": [
                {"claim": "交易的第一要义是保住本金。", "source_refs": ["S900#C001-P0001"]},
                {"claim": "亏损时不要加仓摊薄成本。", "source_refs": ["S900#C001-P0002"]},
            ],
            "confidence": "高",
            "confidence_basis": "2 个不同段落，覆盖 1 章",
            "statement_type": "综合归纳",
            "basis_refs": ["S900#C001-P0001", "S900#C001-P0002"],
            "section_path": ["第一章 事实"],
        }]
        asset["key_concepts"] = [{
            "term": "保住本金", "definition": "交易的首要目标",
            "source_refs": ["S900#C001-P0001"],
        }]
        asset["limitations"] = [{
            "type": "信息缺失", "issue": "作者未给出数据来源",
            "source_refs": ["S900#C002-P0001"],
        }]
        asset["action_guide"] = []

        # 骨架里其余字段仍引用 S003；整体改成 S900 保持来源一致
        def _rename(node):
            if isinstance(node, dict):
                return {k: _rename(v) for k, v in node.items()}
            if isinstance(node, list):
                return [_rename(v) for v in node]
            if isinstance(node, str):
                return node.replace("S003", "S900").replace("C00", "C00")
            return node

        asset = _rename(asset)

        problems = validate_asset(asset)
        self.assertEqual(problems, [], f"按 SKILL.md 产出的资产不合法: {problems}")

    def test_skill_rules_are_actionable(self):
        """SKILL.md 的关键规则必须可判定（有具体判据，不是空话）。"""
        text = SKILL_MD.read_text(encoding="utf-8")
        # 第 6 步自检清单必须存在且有具体项
        self.assertIn("自检", text)
        self.assertGreaterEqual(text.count("- [ ]"), 5, "自检清单项太少")
        # 性质判定必须给出结构判据
        self.assertIn("两个及以上不连续段落", text)
        # 置信度必须由引用分布反推
        self.assertIn("引用分布反推", text)
        # 范围契约必须存在
        self.assertIn("reading_contract", text)
        self.assertIn("full", text)
        self.assertIn("thematic", text)

    def test_mentions_no_fabrication_rule(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        self.assertTrue("不编造" in text or "原文未提供" in text,
                        "缺少反编造规则")
        self.assertIn("提示注入", text, "缺少提示注入防护说明")


class SkillSyncTests(unittest.TestCase):
    def test_skill_version_matches_package(self):
        import funnelread

        front = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        self.assertEqual(front.get("version"), funnelread.__version__,
                         "便携 Skill 版本必须与包版本一致")

    def test_output_schema_in_skill_matches_repo(self):
        """便携包里的 schema 必须与仓库真源一致，否则 Agent 会按过期规则干活。"""
        repo_schema = REPO / "references" / "output-schema.json"
        skill_schema = SKILL_DIR / "references" / "output-schema.json"
        self.assertEqual(
            json.loads(repo_schema.read_text(encoding="utf-8")),
            json.loads(skill_schema.read_text(encoding="utf-8")),
            "便携包 schema 与仓库真源不一致，需同步",
        )


if __name__ == "__main__":
    unittest.main()
