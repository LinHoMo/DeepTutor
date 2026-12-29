"""Obsidian vault projection and gate regression tests."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_schema_1_3 import asset_1_3  # noqa: E402
import check_vault  # noqa: E402
import render_vault  # noqa: E402


def add_display(data) -> None:
    for index, argument in enumerate(data["core_arguments"], start=1):
        argument["display"] = {
            "title": f"短标题{index}",
            "summary": f"第 {index} 条论点的一句话摘要。",
        }


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class VaultProjectionTests(unittest.TestCase):
    def make_results(self, temp: Path) -> tuple[Path, Path]:
        results = temp / "results"
        asset = asset_1_3()
        add_display(asset)
        asset["metadata"]["asset_version"] = "v1"
        asset["metadata"]["title"] = "测试文本"
        write_json(results / "single" / "sample.json", asset)
        vault = results / "obsidian"
        render_vault.build_vault(results, vault, generated_at="2026-01-01T00:00:00+00:00")
        return results, vault

    def test_atomic_notes_and_links_pass_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])
            self.assertEqual(report["notes"], 16)
            self.assertGreater(report["links"], 10)
            manifest = json.loads((vault / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], "vault-3")
            self.assertEqual(manifest["personal_layer"]["policy"], "user_owned_no_overwrite")
            self.assertTrue((vault / "个人层" / "00 我的书架.md").is_file())
            self.assertTrue((vault / "个人层" / "01 我的批注.md").is_file())
            self.assertTrue((vault / "个人层" / "02 跨书 MOC.md").is_file())
            self.assertEqual(manifest["note_counts"]["arguments"], 4)
            self.assertEqual(manifest["note_counts"]["themes"], 3)
            self.assertEqual(manifest["note_counts"]["concepts"], 2)
            self.assertEqual(manifest["note_counts"]["actions"], 3)
            self.assertEqual(manifest["note_counts"]["dataviews"], 1)
            self.assertEqual(manifest["note_counts"]["graph_guides"], 1)
            self.assertTrue((vault / "books" / "S900 测试文本" / "S900 测试文本.md").is_file())
            self.assertTrue((vault / "90 Dataview 索引.md").is_file())
            self.assertTrue((vault / "99 Graph 视图.md").is_file())
            self.assertTrue((vault / ".obsidian" / "graph.json").is_file())

    def test_chapter_notes_use_canonical_block_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            manifest_path = results / "extracted" / "sample" / "manifest.json"
            write_json(manifest_path, {"source_id": "S900", "title": "测试文本"})
            rows = [
                {
                    "source_id": "S900",
                    "chunk_id": "S900-CH-000001",
                    "sequence": 1,
                    "chapter_id": "C002",
                    "chapter_title": "第一章",
                    "text": "第一段原文。\n\n第二段原文。",
                    "source_refs": ["S900#C002-P0001", "S900#C002-P0002"],
                    "pages": ["1"],
                    "section_path": ["第一章"],
                }
            ]
            children = results / "extracted" / "sample" / "children.jsonl"
            children.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
            vault = results / "obsidian"
            render_vault.build_vault(results, vault, generated_at="2026-01-01T00:00:00+00:00")
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])
            self.assertEqual(report["notes"], 17)
            manifest = json.loads((vault / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["note_counts"]["chapters"], 1)
            self.assertEqual(manifest["source_chapters"][0]["chapter_count"], 1)
            chapter = next((vault / "books" / "S900 测试文本" / "chapters").glob("*.md"))
            chapter_text = chapter.read_text(encoding="utf-8")
            self.assertIn("^S900-C002-P0001", chapter_text)
            self.assertIn("^S900-C002-P0002", chapter_text)
            argument = vault / "books" / "S900 测试文本" / "arguments" / "S900-A01 短标题1.md"
            argument_text = argument.read_text(encoding="utf-8")
            self.assertIn("[[S900-C002 第一章#^S900-C002-P0001|S900#C002-P0001]]", argument_text)
            chapter.write_text(chapter_text.replace("^S900-C002-P0001", "^S900-C002-MISSING"), encoding="utf-8")
            broken = check_vault.check_vault(results, vault)
            self.assertFalse(broken["pass"])
            self.assertTrue(any(item["kind"] == "block_link" for item in broken["issues"]))

    def test_stale_asset_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            asset_path = results / "single" / "sample.json"
            data = json.loads(asset_path.read_text(encoding="utf-8"))
            data["metadata"]["asset_version"] = "v2"
            write_json(asset_path, data)
            report = check_vault.check_vault(results, vault)
            self.assertFalse(report["pass"])
            self.assertTrue(any(item["kind"] == "asset" for item in report["issues"]))
            self.assertTrue(any(item["kind"] == "binding" for item in report["issues"]))

    def test_broken_wikilink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            note = vault / "books" / "S900 测试文本" / "arguments" / "S900-A01 短标题1.md"
            note.write_text(note.read_text(encoding="utf-8") + "\n[[不存在的笔记]]\n", encoding="utf-8")
            report = check_vault.check_vault(results, vault)
            self.assertFalse(report["pass"])
            self.assertTrue(any(item["kind"] == "link" for item in report["issues"]))

    def test_personal_notes_survive_regeneration_and_are_not_gated(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            shelf = vault / "个人层" / "00 我的书架.md"
            shelf.write_text("# 我自己的书架\n我的私有内容\n", encoding="utf-8")
            render_vault.build_vault(results, vault, generated_at="2026-01-02T00:00:00+00:00")
            self.assertEqual(shelf.read_text(encoding="utf-8"), "# 我自己的书架\n我的私有内容\n")
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])

    def test_theme_notes_keep_coverage_data_hidden(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            theme = next((vault / "books" / "S900 测试文本" / "themes").glob("*.md"))
            text = theme.read_text(encoding="utf-8")
            self.assertIn("funnelread:theme-meta", text)
            self.assertEqual(text.count('"chapter_ids"'), 1)
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])

    def test_stale_generated_notes_are_pruned_but_user_notes_survive(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            stale = vault / "books" / "S900 测试文本" / "arguments" / "S900-A99 旧论点.md"
            stale.write_text('---\nfunnelread_type: "argument"\n---\n# 旧\n', encoding="utf-8")
            user = vault / "books" / "S900 测试文本" / "我的读者笔记.md"
            user.write_text("# 我自己的笔记\n", encoding="utf-8")
            render_vault.build_vault(results, vault, generated_at="2026-01-03T00:00:00+00:00")
            self.assertFalse(stale.exists())
            self.assertTrue(user.exists())
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])

    def test_action_notes_do_not_leak_python_repr(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            note = next((vault / "books" / "S900 测试文本" / "actions").glob("*.md"))
            text = note.read_text(encoding="utf-8")
            self.assertNotIn("['", text)
            self.assertNotIn("']", text)

    def test_multi_relation_notes_do_not_copy_argument_bodies(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            multi = {
                "schema_version": "1.1",
                "mode": "multi",
                "metadata": {"title": "测试整合", "source_ids": ["S900"], "asset_version": "v1"},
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
                            {"position": "立场甲", "source_ids": ["S900"], "arguments": ["论点摘要"], "source_refs": ["S900#C002-P0001"]}
                        ],
                        "agreement": [],
                        "context_differences": [],
                        "evidence_assessment": "不是同一层面的命题。",
                        "classification": "实质分歧",
                    }
                ],
            }
            write_json(results / "multi" / "测试整合.json", multi)
            render_vault.build_vault(results, vault, generated_at="2026-01-01T00:00:00+00:00")
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])
            multi_notes = sorted((vault / "multi").glob("*.md"))
            self.assertEqual(len(multi_notes), 3)
            for note in multi_notes:
                self.assertNotIn("## 完整主张", note.read_text(encoding="utf-8"))


    def add_chapters(self, results: Path, texts=None, source_id="S900", chapter_id="C002",
                     title="第一章", dir_name="sample") -> None:
        paragraphs = texts if texts is not None else ["第一段原文。", "第二段原文。"]
        refs = [f"{source_id}#{chapter_id}-P{index:04d}" for index in range(1, len(paragraphs) + 1)]
        write_json(results / "extracted" / dir_name / "manifest.json", {"source_id": source_id, "title": "测试文本"})
        row = {
            "source_id": source_id,
            "chunk_id": f"{source_id}-CH-000001",
            "sequence": 1,
            "chapter_id": chapter_id,
            "chapter_title": title,
            "text": "\n\n".join(paragraphs),
            "source_refs": refs,
            "pages": ["1"],
            "section_path": [title],
        }
        children = results / "extracted" / dir_name / "children.jsonl"
        children.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")

    def rebuild(self, results: Path) -> Path:
        vault = results / "obsidian"
        render_vault.build_vault(results, vault, generated_at="2026-01-01T00:00:00+00:00")
        return vault

    def test_chapter_fold_keeps_anchor_list_inside_callout(self):
        """CommonMark：不带 > 的空行会结束引用块，折叠就只盖住标题两行。"""
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            self.add_chapters(results)
            vault = self.rebuild(results)
            chapter = next((vault / "books" / "S900 测试文本" / "chapters").glob("*.md"))
            lines = chapter.read_text(encoding="utf-8").splitlines()
            start = next(index for index, line in enumerate(lines) if line.startswith("> [!quote]- 原文块锚点"))
            tail = lines[start:]
            self.assertTrue(all(line.startswith(">") for line in tail), tail)
            self.assertIn(">", tail)
            self.assertTrue(any(line.startswith("> - ") and "^S900-C002-P0001" in line for line in tail))
            self.assertTrue(check_vault.check_vault(results, vault)["pass"])

    def test_chapter_anchors_keep_full_paragraph_text(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            long_text = "这是一段足够长的原文，" * 12 + "用来验证锚点不再截断。"
            self.add_chapters(results, texts=[long_text, "第二段原文。"])
            vault = self.rebuild(results)
            chapter = next((vault / "books" / "S900 测试文本" / "chapters").glob("*.md"))
            lines = chapter.read_text(encoding="utf-8").splitlines()
            anchor = next(line for line in lines if "^S900-C002-P0001" in line)
            self.assertGreater(len(long_text), 140)
            self.assertIn(long_text, anchor)
            self.assertNotIn("…", anchor)

    def test_chapter_frontmatter_is_slim(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            self.add_chapters(results, texts=["第一段。", "第二段。", "第三段。"])
            vault = self.rebuild(results)
            chapter = next((vault / "books" / "S900 测试文本" / "chapters").glob("*.md"))
            text = chapter.read_text(encoding="utf-8")
            metadata = text.split("---\n")[1]
            body = text.split("---\n", 2)[2]
            self.assertNotIn("source_refs:", metadata)
            self.assertIn("source_ref_count: 3", metadata)
            self.assertIn('source_ref_first: "S900#C002-P0001"', metadata)
            self.assertIn('source_ref_last: "S900#C002-P0003"', metadata)
            self.assertIn("paragraph_count: 3", metadata)
            self.assertLess(metadata.count("\n"), body.count("\n"))
            self.assertTrue(check_vault.check_vault(results, vault)["pass"])

    def test_leaf_notes_have_breadcrumb_back_to_book(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            self.add_chapters(results)
            vault = self.rebuild(results)
            book = vault / "books" / "S900 测试文本"
            for folder in ("arguments", "themes", "concepts", "actions", "chapters"):
                for note in (book / folder).glob("*.md"):
                    lines = note.read_text(encoding="utf-8").splitlines()
                    heading = next(index for index, line in enumerate(lines) if line.startswith("# "))
                    self.assertTrue(
                        lines[heading + 2].startswith("[[S900 测试文本]] › "),
                        (note.name, lines[heading + 2]),
                    )

    def test_argument_notes_link_theme_neighbours(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            arguments = vault / "books" / "S900 测试文本" / "arguments"
            first = (arguments / "S900-A01 短标题1.md").read_text(encoding="utf-8")
            second = (arguments / "S900-A02 短标题2.md").read_text(encoding="utf-8")
            self.assertIn("## 同主题前后篇", first)
            self.assertIn("- 下一篇：[[S900-A02 短标题2]]", first)
            self.assertNotIn("上一篇", first)
            self.assertIn("- 上一篇：[[S900-A01 短标题1]]", second)
            self.assertNotIn("下一篇", second)

    def test_evidence_concept_and_action_anchors_are_clickable(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            self.add_chapters(results)
            vault = self.rebuild(results)
            book = vault / "books" / "S900 测试文本"
            link = "[[S900-C002 第一章#^S900-C002-P0001|S900#C002-P0001]]"
            argument = (book / "arguments" / "S900-A01 短标题1.md").read_text(encoding="utf-8")
            evidence_line = next(line for line in argument.splitlines() if line.startswith("> - "))
            self.assertIn(link, evidence_line)
            concept = next((book / "concepts").glob("*.md")).read_text(encoding="utf-8")
            self.assertIn("## 来源锚点", concept)
            self.assertIn(link, concept)
            action = next((book / "actions").glob("*.md")).read_text(encoding="utf-8")
            self.assertIn("## 来源锚点", action)
            self.assertIn(link, action)
            self.assertTrue(check_vault.check_vault(results, vault)["pass"])

    def test_link_description_equal_to_title_is_omitted(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            self.add_chapters(results)
            vault = self.rebuild(results)
            book = vault / "books" / "S900 测试文本"
            chapter = next((book / "chapters").glob("*.md")).read_text(encoding="utf-8")
            self.assertIn("- [[S900-A01 短标题1]]\n", chapter)
            self.assertNotIn("- [[S900-A01 短标题1]] — 短标题1", chapter)
            theme = next((book / "themes").glob("*.md")).read_text(encoding="utf-8")
            self.assertNotIn("]] — 短标题", theme)

    def test_safe_stem_cuts_at_semantic_boundary(self):
        self.assertEqual(
            render_vault.safe_stem("把情绪信号记成反向指标：最想加仓和解套的时…", limit=42),
            "把情绪信号记成反向指标",
        )
        self.assertEqual(
            render_vault.safe_stem("把「贵上极则反贱」「人弃我取」当作周期与反…", limit=42),
            "把「贵上极则反贱」「人弃我取」",
        )
        stem = render_vault.safe_stem("很长的标题" * 30, limit=20)
        self.assertNotIn("…", stem)
        self.assertLessEqual(len(stem), 20)
        self.assertEqual(render_vault.safe_stem(""), "未命名")

    def test_book_argument_index_is_a_list_not_a_table(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            text = (vault / "books" / "S900 测试文本" / "S900 测试文本.md").read_text(encoding="utf-8")
            self.assertIn("## 论点速查", text)
            self.assertNotIn("| # | 论点 |", text)
            self.assertIn("- [[S900-A01 短标题1]]（事实与结论 · 中）", text)

    def test_dataview_queries_are_limited(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            text = (vault / "90 Dataview 索引.md").read_text(encoding="utf-8")
            blocks = re.findall(r"```dataview\n(.*?)```", text, re.S)
            self.assertTrue(blocks)
            for block in blocks:
                self.assertIn("LIMIT", block)

    def test_personal_templates_are_list_based(self):
        with tempfile.TemporaryDirectory() as temp:
            results, vault = self.make_results(Path(temp))
            shelf = (vault / "个人层" / "00 我的书架.md").read_text(encoding="utf-8")
            self.assertNotIn("|", shelf)
            self.assertIn("- [[S900 测试文本]]", shelf)
            self.assertIn("- 状态：未读", shelf)
            moc = (vault / "个人层" / "02 跨书 MOC.md").read_text(encoding="utf-8")
            self.assertNotIn("|", moc)
            self.assertIn("- 我的问题：", moc)

    def test_multi_anchors_resolve_to_the_right_book(self):
        with tempfile.TemporaryDirectory() as temp:
            results, _ = self.make_results(Path(temp))
            asset = asset_1_3()
            add_display(asset)
            asset["metadata"]["asset_version"] = "v1"
            asset["metadata"]["title"] = "测试文本"
            second = json.loads(json.dumps(asset, ensure_ascii=False).replace("S900", "S901"))
            write_json(results / "single" / "sample2.json", second)
            self.add_chapters(results, source_id="S900", dir_name="sample")
            self.add_chapters(results, source_id="S901", dir_name="sample2")
            multi = {
                "schema_version": "1.1",
                "mode": "multi",
                "metadata": {"title": "测试整合", "source_ids": ["S900", "S901"], "asset_version": "v1"},
                "consensus_lib": [
                    {
                        "category": "测试共识",
                        "consensus": "两书都要求独立验证。",
                        "source_ids": ["S900", "S901"],
                        "source_refs": ["S901#C002-P0001"],
                        "complementary_points": [],
                        "independence": "独立验证",
                        "confidence": "中",
                    }
                ],
                "divergence_list": [],
            }
            write_json(results / "multi" / "测试整合.json", multi)
            vault = self.rebuild(results)
            report = check_vault.check_vault(results, vault)
            self.assertTrue(report["pass"], report["issues"])
            consensus = next((vault / "multi").glob("M01*.md")).read_text(encoding="utf-8")
            self.assertIn("[[S901-C002 第一章#^S901-C002-P0001|S901#C002-P0001]]", consensus)
            self.assertNotIn("[[S900-C002 第一章#^S901", consensus)


if __name__ == "__main__":
    unittest.main()
