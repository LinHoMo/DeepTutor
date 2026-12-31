"""v2 内核测试：锚点/引用/契约/门禁/存储/项目布局。

全部进程内、零外部依赖、不读 project/（被 .gitignore 排除的真书数据）。
真书兼容性测试单独放在 test_v2_session.py，带 skipUnless 守卫。
"""

import json
import re
import tempfile
import unittest
from pathlib import Path

from funnelread.core import ident, refs
from funnelread.core.contract import (
    ChapterDisposition,
    ReadingContract,
    validate_reading_contract,
)
from funnelread.core.gates import GateContext, gates_ok, run_gates
from funnelread.core.prepare import parse_text, write_extracted
from funnelread.core.refs import AnchorIndex
from funnelread.core.store import Store, object_id, sha256_bytes
from funnelread.projects.personal import create_project, load_project, slugify

REPO = Path(__file__).resolve().parents[1]


class TestIdent(unittest.TestCase):
    def test_patterns_match_output_schema(self):
        """内核正则与契约唯一真源 output-schema.json 对齐。"""
        schema = json.loads((REPO / "references" / "output-schema.json").read_text(encoding="utf-8"))
        source_re = re.compile(schema["patterns"]["source_id"])
        arg_re = re.compile(schema["patterns"]["argument_id"])
        ref_re = re.compile(schema["patterns"]["source_ref"])
        self.assertTrue(source_re.match("S001"))
        self.assertTrue(arg_re.match("S001-A01"))
        for good in ["S001#C003-P0002", "S001#C003-P0002-P0005",
                     "S001#C003-P0002~P0005", "S001#p.12", "S001#p.12-14",
                     "S001#section:第一章"]:
            self.assertTrue(ref_re.match(good), good)
            self.assertNotEqual(ident.parse_ref(good)["kind"], "invalid", good)
        for bad in ["S001#P0002", "S1#C003-P0002", "S001#C03-P0002", "随便"]:
            self.assertFalse(ref_re.match(bad), bad)
            self.assertEqual(ident.parse_ref(bad)["kind"], "invalid", bad)

    def test_format_and_parse_roundtrip(self):
        ref = ident.format_paragraph_ref("S002", "C004", 1)
        self.assertEqual(ref, "S002#C004-P0001")
        parsed = ident.parse_ref(ref)
        self.assertEqual((parsed["source"], parsed["chapter"], parsed["start"]),
                         ("S002", "C004", 1))
        block = ident.BlockId.parse(ref)
        self.assertEqual(str(block), ref)

    def test_range_expansion(self):
        parsed = ident.parse_ref("S001#C003-P0002~P0005")
        self.assertEqual((parsed["start"], parsed["end"]), (2, 5))


class TestAnchorIndex(unittest.TestCase):
    def test_annotated_paragraphs_override_cross_page_parents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "content.md").write_text(
                "<!-- S900#C001-P0001 -->\n<!-- pages: 1 -->\n甲\n"
                "<!-- S900#C001-P0002 -->\n<!-- pages: 2 -->\n乙\n",
                encoding="utf-8",
            )
            parents = [
                {"ref": "S900#C001-P0001", "pages": [1, 2], "text": "甲乙"},
                {"pages": [3], "text": "丙"},
            ]
            (root / "parents.jsonl").write_text(
                "\n".join(json.dumps(p) for p in parents), encoding="utf-8"
            )
            index = AnchorIndex.from_extract_dir(root)
            self.assertEqual(index.pages, {"1": ["甲"], "2": ["乙"], "3": ["丙"]})
            self.assertEqual(index.paragraphs["S900#C001-P0001"], "甲")

    TEXT = (
        "<!-- S900#C001 -->\n# 第一章\n\n"
        "<!-- S900#C001-P0001 -->\n第一段正文。\n\n"
        "<!-- pages: 3 -->\n"
        "<!-- S900#C001-P0002 -->\n第二段含数字 42。\n\n"
        "<!-- S900#C002 -->\n# 第二章\n\n"
        "<!-- S900#C002-P0001 -->\n另一章的段落。\n"
    )

    def setUp(self):
        self.index = AnchorIndex.from_text(self.TEXT)

    def test_paragraph_exists_and_text(self):
        self.assertTrue(self.index.exists("S900#C001-P0001"))
        self.assertEqual(self.index.text("S900#C001-P0001"), "第一段正文。")

    def test_range_requires_both_endpoints(self):
        self.assertTrue(self.index.exists("S900#C001-P0001-P0002"))
        self.assertFalse(self.index.exists("S900#C001-P0001-P0009"))

    def test_page_and_section(self):
        self.assertTrue(self.index.exists("S900#p.3"))
        self.assertFalse(self.index.exists("S900#p.4"))
        self.assertTrue(self.index.exists("S900#section:第二章"))
        self.assertFalse(self.index.exists("S900#section:不存在"))

    def test_missing_ref_returns_none_not_guess(self):
        self.assertIsNone(self.index.text("S900#C001-P0099"))

    def test_compat_ref_exists(self):
        markers = (set(self.index.paragraphs), set(self.index.pages), self.TEXT)
        self.assertTrue(refs.ref_exists("S900#C001-P0002", markers))
        self.assertFalse(refs.ref_exists("S900#C009-P0001", markers))


class TestPrepare(unittest.TestCase):
    MD = "# 甲\n\n第一段。\n\n第二段。\n\n# 乙\n\n第三段。\n"

    def test_deterministic(self):
        a = parse_text(self.MD, "书", "S900")
        b = parse_text(self.MD, "书", "S900")
        self.assertEqual(a.chapter_texts(), b.chapter_texts())
        self.assertEqual([c.chapter_id for c in a.chapters], ["C001", "C002"])
        self.assertEqual(a.paragraph_count(), 3)

    def test_unheaded_single_chapter_warning(self):
        book = parse_text("没有标题的长文。\n\n第二段。", "书", "S900")
        self.assertEqual(len(book.chapters), 1)
        self.assertEqual(book.structure_origin, "single")
        self.assertTrue(book.warnings)

    def test_extracted_layer_files_and_compat(self):
        book = parse_text(self.MD, "书", "S900")
        with tempfile.TemporaryDirectory() as tmp:
            out = write_extracted(book, Path(tmp) / "x")
            for name in ("manifest.json", "content.md", "parents.jsonl",
                         "children.jsonl", "quality.json"):
                self.assertTrue((out / name).exists(), name)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["statistics"]["chapter_count"], 2)
            self.assertEqual(manifest["extraction"]["backend"], "text")
            # 重建的 AnchorIndex 能解析全部锚点
            index = AnchorIndex.from_extract_dir(out)
            for cid, paras in book.chapter_texts().items():
                for ref, _text in paras:
                    self.assertTrue(index.exists(ref), ref)

    def test_structure_map_only_regroups(self):
        text = "一。\n\n二。\n\n三。\n\n四。\n"
        smap = [{"heading": "前", "start_paragraph": 1, "end_paragraph": 2},
                {"heading": "后", "start_paragraph": 3, "end_paragraph": 4}]
        book = parse_text(text, "书", "S900", structure_map=smap)
        self.assertEqual([c.heading for c in book.chapters], ["前", "后"])
        all_text = [p.text for c in book.chapters for p in c.paragraphs]
        self.assertEqual(all_text, ["一。", "二。", "三。", "四。"])


class TestContract(unittest.TestCase):
    def _disps(self):
        return [ChapterDisposition("C001", "read_cited"),
                ChapterDisposition("C002", "read_background", "短章结集，引用率低"),
                ChapterDisposition("C003", "not_read", "范围外")]

    def test_full_forbids_unread(self):
        contract = ReadingContract(scope="full")
        report = validate_reading_contract(contract, self._disps(),
                                           {"C001": 3, "C002": 2, "C003": 4})
        self.assertFalse(report.ok)
        self.assertTrue(any("C003" in v for v in report.violations))

    def test_thematic_target_must_be_read(self):
        contract = ReadingContract(scope="thematic", target_chapters=["C001"])
        report = validate_reading_contract(contract, self._disps(),
                                           {"C001": 3, "C002": 2, "C003": 4})
        self.assertTrue(report.ok)

    def test_thematic_unread_target_fails(self):
        contract = ReadingContract(scope="thematic", target_chapters=["C003"])
        report = validate_reading_contract(contract, self._disps(),
                                           {"C001": 3, "C002": 2, "C003": 4})
        self.assertFalse(report.ok)

    def test_read_cited_needs_actual_citation(self):
        contract = ReadingContract(scope="full")
        disps = [ChapterDisposition("C001", "read_cited")]
        report = validate_reading_contract(contract, disps, {"C001": 3},
                                           cited_chapters=[])
        self.assertFalse(report.ok)
        self.assertTrue(any("read_cited" in v for v in report.violations))

    def test_missing_disposition_fails(self):
        contract = ReadingContract(scope="full")
        report = validate_reading_contract(contract, [], {"C001": 3})
        self.assertFalse(report.ok)


class TestStore(unittest.TestCase):
    def test_put_dedupe_link_resolve_gc(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            data = "同一份内容".encode("utf-8")
            oid1 = store.put_bytes(data)
            oid2 = store.put_bytes(data)
            self.assertEqual(oid1, oid2)
            self.assertEqual(store.stats()["objects"], 1)
            store.link("S900", "report.md", oid1)
            self.assertEqual(store.resolve(store.links / "S900" / "report.md"), data)
            # 无引用对象可回收
            orphan = store.put_bytes(b"orphan")
            self.assertEqual(store.gc()["removed"], 1)
            self.assertEqual(store.resolve(store.links / "S900" / "report.md"), data)
            self.assertIsNone(store.resolve(store.links / "S900" / "missing.md"))

    def test_hash_uppercase_compat(self):
        self.assertEqual(sha256_bytes(b"abc"), sha256_bytes(b"abc").upper())
        self.assertEqual(len(object_id(sha256_bytes(b"abc"))), 16)


class TestProjectLayout(unittest.TestCase):
    def test_create_load_and_mine_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "我的书"
            proj = create_project(root, "我的书")
            self.assertTrue((root / "project.json").exists())
            mine = proj.mine_dir()
            self.assertEqual(sorted(p.name for p in mine.glob("*.md")),
                             ["00 我的书架.md", "01 我的批注.md", "02 跨书 MOC.md"])
            # 用户改写个人层后，重新 load 不覆盖
            (mine / "01 我的批注.md").write_text("我的想法", encoding="utf-8")
            again = load_project(root)
            self.assertEqual((mine / "01 我的批注.md").read_text(encoding="utf-8"), "我的想法")
            # 状态可手改
            again.manifest.status = "reading"
            again.save()
            self.assertEqual(load_project(root).manifest.status, "reading")

    def test_portable_no_repo_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "p", "可搬迁")
            record = proj.add_source(REPO / "tests" / "fixtures" / "paper.md", "S900")
            self.assertEqual(record["source_id"], "S900")
            self.assertTrue((proj.sources_dir() / record["path"]).exists())
            # 登记路径是项目相对的
            self.assertFalse(Path(record["path"]).is_absolute())
            status = proj.status_report()
            self.assertTrue(status["layers"]["sources"])

    def test_slugify(self):
        self.assertEqual(slugify("史记·货殖列传"), "史记-货殖列传")
        self.assertEqual(slugify("  "), "untitled")


class TestGatesInProcess(unittest.TestCase):
    def _ctx(self):
        from funnelread.core.prepare import parse_text
        book = parse_text("# 甲\n\n数字 42 的段落。\n\n另一段。\n", "书", "S900")
        index = AnchorIndex.from_text(book.anchored_text("C001"))
        asset = {
            "schema_version": "1.3", "mode": "single",
            "metadata": {"title": "书", "source_ids": ["S900"], "text_type": "book",
                         "extraction_status": "complete", "missing_information": [],
                         "reading_contract": {"scope": "full", "reading_mode": "fresh",
                                              "target_chapters": [], "target_themes": [],
                                              "chapter_disposition_file": "d.json",
                                              "source_manifest_sha256": "0" * 64},
                         "citation_coverage": {"chapters_with_text": 1, "chapters_cited": 1,
                                               "cited_ratio": 1.0, "uncited_chapters": []}},
            "core_topic": {"question": "q", "conclusion": "c", "source_refs": ["S900#C001-P0001"]},
            "logic_framework": [], "audience": {"target_readers": [], "problems_solved": []},
            "core_arguments": [{
                "argument_id": "S900-A01", "argument": "数字 42 的段落。",
                "evidence": [{"claim": "数字 42 的段落。", "source_refs": ["S900#C001-P0001"]}],
                "source_refs": ["S900#C001-P0001"], "statement_type": "原文主张",
                "confidence": "低", "confidence_basis": "单一锚点，无跨章佐证", "section_path": ["甲"]}],
            "key_concepts": [], "theme_tree": [
                {"theme": "甲", "summary": "甲", "chapter_ids": ["C001"],
                 "argument_ids": ["S900-A01"], "source_refs": ["S900#C001-P0001"]}],
            "action_guide": [],
            "ai_usage": {"applicable_scenarios": [], "prerequisites": [],
                         "reasoning_boundaries": [], "complementary_contexts": []},
            "application_boundary": {"assumptions": [], "applicable_contexts": [],
                                     "excluded_contexts": [], "source_refs": []},
            "limitations": [], "interpretations": [],
        }
        return GateContext(asset=asset, anchors=index), book

    def test_core_profile_passes_and_is_fast(self):
        import time
        ctx, _ = self._ctx()
        t0 = time.perf_counter()
        reports = run_gates(ctx, "core")
        elapsed = time.perf_counter() - t0
        self.assertTrue(gates_ok(reports), [r.violations for r in reports])
        self.assertLess(elapsed, 1.0)

    def test_fabricated_anchor_fails(self):
        ctx, _ = self._ctx()
        ctx.asset["core_arguments"][0]["source_refs"] = ["S900#C001-P0099"]
        ctx.asset["core_arguments"][0]["evidence"][0]["source_refs"] = ["S900#C001-P0099"]
        reports = run_gates(ctx, "core")
        self.assertFalse(gates_ok(reports))
        self.assertTrue(any(r.name == "ref_exists" and not r.ok for r in reports))

    def test_number_mismatch_fails(self):
        ctx, _ = self._ctx()
        ctx.asset["core_arguments"][0]["evidence"][0]["claim"] = "数字 99 的段落。"
        reports = run_gates(ctx, "core")
        self.assertTrue(any(r.name == "numbers" and not r.ok for r in reports))


if __name__ == "__main__":
    unittest.main()
