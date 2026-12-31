"""report-v1 渲染与投影门禁的回归测试。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_schema_1_3 import asset_1_3  # noqa: E402
import render_report  # noqa: E402


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def add_display(data) -> None:
    for index, argument in enumerate(data["core_arguments"], start=1):
        argument["display"] = {
            "title": f"短标题{index}",
            "summary": f"第 {index} 条论点的一句话摘要。",
            "aliases": [],
            "tags": ["测试"],
        }


def github_slug(text: str) -> str:
    """独立实现 GitHub slug 规则，用来核对目录链接与真实 H3 是否对得上。"""
    kept = "".join(char for char in text.lower() if char.isalnum() or char in "_- ")
    return kept.strip().replace(" ", "-")


def run_checker(results: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "funnelread" / "toolchain" / "core" / "check_report_consistency.py"),
            "--results-dir",
            str(results),
            "--output",
            str(results / "quality" / "report-consistency.json"),
            *extra,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


class RenderReportTests(unittest.TestCase):
    def make_results(self, temp: Path) -> tuple[Path, Path, Path]:
        results = temp / "results"
        asset = asset_1_3()
        add_display(asset)
        asset["metadata"]["asset_version"] = "v1"
        asset_path = results / "single" / "sample.json"
        write_json(asset_path, asset)
        report_path = asset_path.with_suffix(".md")
        report_path.write_text(render_report.render(asset, asset_path), encoding="utf-8")
        return results, asset_path, report_path

    def test_report_is_projection_consistent(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8")
            self.assertIn("funnelread_projection: report-v1", text)
            self.assertIn("asset_sha256:", text)
            self.assertIn("[READING-BOUNDARY]", text)
            for argument in asset_1_3()["core_arguments"]:
                self.assertIn(f"### {argument['argument_id']}", text)
                self.assertIn(f"funnelread:refs {argument['argument_id']}", text)
            proc = run_checker(results, "--require-strict-refs")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            summary = json.loads((results / "quality" / "report-consistency.json").read_text(encoding="utf-8"))["summary"]
            self.assertEqual(summary["version_mismatch"], 0)
            self.assertEqual(summary["projection_mismatch"], 0)
            self.assertEqual(summary["reference_drift"], 0)

    def test_stale_asset_version_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8").replace('asset_version: "v1"', 'asset_version: "v0"')
            report_path.write_text(text, encoding="utf-8")
            proc = run_checker(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            summary = json.loads((results / "quality" / "report-consistency.json").read_text(encoding="utf-8"))["summary"]
            self.assertEqual(summary["version_mismatch"], 1)

    def test_stale_asset_hash_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8")
            text = text.replace("asset_sha256:", "asset_sha256: \"0\" * 64 #", 1)
            report_path.write_text(text, encoding="utf-8")
            proc = run_checker(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

    def test_section_and_page_refs_survive_projection(self):
        """report-v1 隐藏锚点行必须保留 page/section 形式，不能只支持段落锚点。"""
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            asset = asset_1_3()
            add_display(asset)
            asset["metadata"]["asset_version"] = "v1"
            asset["core_arguments"][0]["source_refs"] = ["S900#p.12", "S900#section:第一章"]
            asset_path = results / "single" / "sample.json"
            write_json(asset_path, asset)
            report_path = asset_path.with_suffix(".md")
            report_path.write_text(render_report.render(asset, asset_path), encoding="utf-8")
            proc = run_checker(results)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_delivery_and_snapshot_render_identical(self):
        """交付副本与 reanalysis 快照必须生成逐字相同的报告，否则发布哈希会对不上。"""
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            asset = asset_1_3()
            add_display(asset)
            delivery = results / "single" / "sample.json"
            snapshot = results / "reanalysis" / "v1" / "sample.json"
            write_json(delivery, asset)
            write_json(snapshot, asset)
            delivery_text = render_report.render(asset, delivery)
            snapshot_text = render_report.render(asset, snapshot)
            self.assertEqual(delivery_text, snapshot_text)
            self.assertIn("category/results", delivery_text)

    def test_multi_report_is_projection_consistent(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            sample = asset_1_3()
            add_display(sample)
            argument = dict(sample["core_arguments"][0])
            multi = {
                "schema_version": "1.1",
                "mode": "multi",
                "metadata": {
                    "title": "测试两书整合",
                    "source_ids": ["S900", "S901"],
                    "selection": {"total_source_arguments": 4},
                },
                "documents": [
                    {
                        "source_id": "S900",
                        "title": "测试来源",
                        "core_topic": "整合问题",
                        "core_arguments": [argument],
                        "key_concepts": [],
                    }
                ],
                "category_list": [
                    {"category": "测试类别", "characteristics": "测试特征", "source_ids": ["S900"]}
                ],
                "consensus_lib": [
                    {
                        "category": "测试共识",
                        "consensus": "两书都要求独立验证。",
                        "source_ids": ["S900"],
                        "source_refs": ["S900#C002-P0001"],
                        "complementary_points": [],
                        "independence": "独立验证",
                        "confidence": "中",
                    }
                ],
                "divergence_list": [
                    {
                        "topic": "测试分歧",
                        "positions": [
                            {
                                "position": "立场甲",
                                "source_ids": ["S900"],
                                "arguments": ["论点摘要"],
                                "source_refs": ["S900#C002-P0001"],
                            }
                        ],
                        "agreement": [],
                        "context_differences": [],
                        "evidence_assessment": "不是同一层面的命题。",
                        "classification": "实质分歧",
                    }
                ],
                "integrated_framework": {
                    "core_topic": "整合问题",
                    "logic_framework": [{"step": 1, "title": "第一步", "summary": "先定边界。"}],
                },
                "action_guide": [{"step": 1, "action": "先做盘点。", "basis": "综合归纳", "prerequisites": []}],
                "application_boundary": {"assumptions": [], "applicable_contexts": [], "excluded_contexts": []},
                "limitations": [{"type": "局限", "issue": "测试局限。"}],
            }
            multi_path = results / "multi" / "sample.json"
            write_json(multi_path, multi)
            report_path = multi_path.with_suffix(".md")
            report_path.write_text(render_report.render(multi, multi_path), encoding="utf-8")
            text = report_path.read_text(encoding="utf-8")
            self.assertIn("funnelread_projection: report-v1", text)
            self.assertIn("mode: multi", text)
            self.assertIn("### S900-A01", text)
            self.assertIn("## 选录论点", text)
            self.assertIn("funnelread:refs S900-A01", text)
            # 手机窄屏：全景清单与分类聚类都必须是列表，不得留 3 列表格
            self.assertIn("- **S900**《测试来源》：选录论点 1 条", text)
            self.assertIn("- **测试类别**：测试特征（来源：S900）", text)
            self.assertNotIn("| 来源 | 标题 | 选录论点 |", text)
            self.assertNotIn("| 类别 | 特征 | 来源 |", text)
            proc = run_checker(results, "--require-strict-refs")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((results / "quality" / "report-consistency.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["version_mismatch"], 0)
            self.assertEqual(report["summary"]["projection_mismatch"], 0)

    def test_legacy_multi_report_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            multi = {
                "schema_version": "1.1",
                "mode": "multi",
                "metadata": {"title": "旧 multi", "source_ids": ["S900"]},
                "documents": [{"source_id": "S900", "core_arguments": []}],
                "consensus_lib": [],
                "divergence_list": [],
                "action_guide": [],
                "limitations": [],
            }
            multi_path = results / "multi" / "legacy.json"
            write_json(multi_path, multi)
            multi_path.with_suffix(".md").write_text("# legacy\n\n## 核心论点\n\n1. **旧格式**\n", encoding="utf-8")
            proc = run_checker(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            report = json.loads((results / "quality" / "report-consistency.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["legacy_assets"], 1)


    def test_legacy_single_report_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            asset = asset_1_3()
            add_display(asset)
            write_json(results / "single" / "sample.json", asset)
            (results / "single" / "sample.md").write_text("# legacy\n\n## 核心论点\n\n1. **旧格式**\n", encoding="utf-8")
            proc = run_checker(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            report = json.loads((results / "quality" / "report-consistency.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["legacy_assets"], 1)


    def test_heading_slug_follows_github_rules(self):
        self.assertEqual(render_report.heading_slug("S002-A01 先算清能亏多少"), "s002-a01-先算清能亏多少")
        self.assertEqual(render_report.heading_slug("主题 1｜事实与结论"), "主题-1事实与结论")
        self.assertEqual(render_report.heading_slug("审计附录"), "审计附录")
        seen: dict = {}
        self.assertEqual(render_report.heading_slug("同名标题", seen), "同名标题")
        self.assertEqual(render_report.heading_slug("同名标题", seen), "同名标题-1")

    def test_argument_map_links_match_rendered_headings(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8")
            headings = re.findall(r"^### (.+)$", text, re.M)
            slugs = {github_slug(item) for item in headings}
            section = text.split("## 论点地图", 1)[1].split("\n## ", 1)[0]
            targets = re.findall(r"\]\(#([^)]+)\)", section)
            self.assertEqual(len(targets), len(asset_1_3()["core_arguments"]))
            for target in targets:
                self.assertIn(target, slugs)
            self.assertIn("[短标题1](#s900-a01-短标题1)", section)
            self.assertNotIn("| # | 短标题 |", section)

    def test_audit_appendix_is_collapsed_list(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8")
            self.assertIn("> [!info]- 逐条核对（4 条论点 · 展开核对）", text)
            self.assertNotIn("| ID | 性质 |", text)
            self.assertIn(">   - 位置：", text)
            lines = text.splitlines()
            start = next(index for index, line in enumerate(lines) if line.startswith("> [!info]- 逐条核对"))
            end = next(index for index in range(start + 1, len(lines)) if not lines[index].startswith(">"))
            self.assertTrue(all(line.startswith(">") for line in lines[start:end]))

    def test_evidence_refs_keep_code_and_jump_link(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8")
            self.assertIn("`S900#C002-P0001` [出处](#审计附录)", text)

    def test_concept_list_is_counted_by_gate(self):
        """关键概念改列表（手机窄屏友好），门禁必须照样数得对。"""
        with tempfile.TemporaryDirectory() as temp:
            results, _, report_path = self.make_results(Path(temp))
            text = report_path.read_text(encoding="utf-8")
            self.assertNotIn("| 概念 | 定义 |", text)
            bullets = [line for line in text.splitlines() if line.startswith("- **")]
            self.assertGreaterEqual(len(bullets), 2)
            proc = run_checker(results, "--require-strict-refs")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_gate_counts_both_concept_layouts(self):
        """表格版式与列表版式都必须得到同一个 concept_count。"""
        sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))
        from core.check_report_consistency import concept_count  # noqa: PLC0415

        table = ["## 关键概念", "", "| 概念 | 定义 |", "|---|---|", "| 甲 | 定义一 |", "| 乙 | 定义二 |"]
        bullets = ["## 关键概念", "", "- **甲**：定义一", "- **乙**：定义二"]
        self.assertEqual(concept_count(table, 0, len(table)), 2)
        self.assertEqual(concept_count(bullets, 0, len(bullets)), 2)


if __name__ == "__main__":
    unittest.main()
