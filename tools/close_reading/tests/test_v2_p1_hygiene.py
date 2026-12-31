"""P1 三项能力测试：lint 预检、verifiability（无法确认）、跳过前言章。"""

import json
import tempfile
import unittest
from pathlib import Path

from funnelread.engine.lint import lint_asset, lint_file
from funnelread.engine.session import ReadingSession, front_matter_chapters
from funnelread.core.prepare import from_markers
from funnelread.projects.personal import create_project
from funnelread.readers import DeterministicReader
from funnelread.core.asset import validate_asset

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "plain-text" / "book.md"

REAL_S003 = REPO / "project" / "classics" / "single" / "03-史记货殖列传.json"


def _project(tmp: Path):
    proj = create_project(tmp / "p", "夹具书")
    session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
    session.prepare(FIXTURE.read_text(encoding="utf-8"), title="夹具书")
    return proj, session


class LintTests(unittest.TestCase):
    def test_clean_asset_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            _proj, session = _project(Path(tmp))
            session.read()
            asset = session.assemble(session.merge())
            report = lint_asset(asset)
            self.assertTrue(report.ok, [i.to_dict() for i in report.errors()])

    def test_duplicate_argument_id_caught(self):
        asset = {"metadata": {"source_ids": ["S900"]}, "core_arguments": [
            {"argument_id": "S900-A01", "argument": "第一条。", "source_refs": ["S900#C001-P0001"]},
            {"argument_id": "S900-A01", "argument": "重复 ID。", "source_refs": ["S900#C001-P0002"]},
        ]}
        report = lint_asset(asset)
        errors = [i.message for i in report.errors()]
        self.assertTrue(any("重复" in m for m in errors))

    def test_bad_ref_gets_suggested_fix(self):
        asset = {"metadata": {"source_ids": ["S900"]}, "core_arguments": [
            {"argument_id": "S900-A01", "argument": "x",
             "source_refs": ["S900#c001-P0001"]},   # 小写 c
        ]}
        report = lint_asset(asset)
        errors = [i for i in report.errors() if "语法错误" in i.message]
        self.assertEqual(len(errors), 1)
        self.assertIn("S900#C001", errors[0].fix, "应给出自动修法")

    def test_empty_fields_caught(self):
        asset = {"metadata": {"source_ids": []}, "core_arguments": [
            {"argument_id": "S900-A01", "argument": "", "source_refs": []},
        ]}
        report = lint_asset(asset)
        messages = [i.message for i in report.errors()]
        self.assertTrue(any("argument 为空" in m for m in messages))
        self.assertTrue(any("source_refs 为空" in m for m in messages))
        self.assertTrue(any("source_ids" in i.where or "source_ids" in i.message
                            for i in report.errors()))

    def test_synthesis_without_basis_refs(self):
        asset = {"metadata": {"source_ids": ["S900"]}, "core_arguments": [
            {"argument_id": "S900-A01", "argument": "归纳。",
             "statement_type": "综合归纳", "source_refs": ["S900#C001-P0001"]},
        ]}
        report = lint_asset(asset)
        self.assertTrue(any("basis_refs" in i.message for i in report.errors()))

    def test_image_residue_in_evidence(self):
        """S001 的真实缺陷：分数符号被 OCR 替换成图片链接。"""
        asset = {"metadata": {"source_ids": ["S900"]}, "core_arguments": [
            {"argument_id": "S900-A01", "argument": "价格到了 112 块。",
             "source_refs": ["S900#C001-P0001"],
             "evidence": [{"claim": "回踩到了112![](../Images/2.png)块",
                           "source_refs": ["S900#C001-P0001"]}]},
        ]}
        report = lint_asset(asset)
        warnings = [i for i in report.warnings() if "图片引用" in i.message]
        self.assertEqual(len(warnings), 1)
        self.assertIn("evidence", warnings[0].where)

    def test_lint_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.json"
            path.write_text(json.dumps(
                {"metadata": {"source_ids": ["S900"]},
                 "core_arguments": [{"argument_id": "S900-A01", "argument": "x",
                                     "source_refs": ["bad-ref"]}]},
                ensure_ascii=False), encoding="utf-8")
            report = lint_file(path)
            self.assertEqual(report.asset_path, str(path))
            self.assertFalse(report.ok)

    @unittest.skipUnless(REAL_S003.exists(), "real data gitignored")
    def test_real_s003_passes(self):
        report = lint_file(REAL_S003)
        self.assertTrue(report.ok, [i.to_dict() for i in report.errors()])

    @unittest.skipUnless((REPO / "project" / "investing").exists(), "real data gitignored")
    def test_real_s001_flags_image_residue(self):
        report = lint_file(REPO / "project" / "investing" / "single" / "01-股票作手回忆录.json")
        self.assertTrue(any("图片引用" in i.message for i in report.warnings()),
                        [i.to_dict() for i in report.warnings()])


class VerifiabilityTests(unittest.TestCase):
    def _base(self):
        return {
            "schema_version": "1.3", "mode": "single",
            "metadata": {"title": "t", "source_ids": ["S900"], "text_type": "book",
                         "extraction_status": "complete", "reader_status": "not_tested",
                         "reading_contract": {"scope": "full"},
                         "source_manifest_sha256": "0" * 64,
                         "citation_coverage": {"chapters_with_text": 1, "chapters_cited": 1,
                                               "coverage_ratio": 1.0}},
            "core_topic": {"question": "q", "conclusion": "c", "source_refs": ["S900#C001-P0001"]},
            "theme_tree": [],
            "core_arguments": [{
                "argument_id": "S900-A01", "argument": "a",
                "source_refs": ["S900#C001-P0001", "S900#C001-P0002"],
                "evidence": [{"claim": "c", "source_refs": ["S900#C001-P0001"]}],
                "confidence": "低", "confidence_basis": "单一锚点",
                "statement_type": "原文主张", "section_path": ["甲"],
            }],
            "limitations": [], "interpretations": [], "action_guide": [],
        }

    def test_unverifiable_requires_reason(self):
        asset = self._base()
        asset["core_arguments"][0]["verifiability"] = "unverifiable"
        problems = [p for p in validate_asset(asset) if "verifiability" in p]
        self.assertTrue(any("verifiability_reason" in p for p in problems))

    def test_unverifiable_with_reason_passes(self):
        asset = self._base()
        asset["core_arguments"][0]["verifiability"] = "unverifiable"
        asset["core_arguments"][0]["verifiability_reason"] = "原文只给结论，没有数据来源"
        problems = [p for p in validate_asset(asset) if "verifiability" in p]
        self.assertEqual(problems, [])

    def test_bogus_value_rejected(self):
        asset = self._base()
        asset["core_arguments"][0]["verifiability"] = "maybe"
        problems = [p for p in validate_asset(asset) if "verifiability" in p]
        self.assertTrue(any("must be one of" in p for p in problems))

    def test_absent_field_is_fine(self):
        asset = self._base()
        self.assertEqual([p for p in validate_asset(asset) if "verifiability" in p], [])


class FrontMatterTests(unittest.TestCase):
    def _book(self, headings):
        lines = []
        for index, heading in enumerate(headings, start=1):
            lines.append(f"<!-- S001#C{index:03d} -->")
            lines.append(f"# {heading}\n")
            lines.append("<!-- S001#C%03d-P0001 -->" % index)
            lines.append("正文段落内容。\n")
        return from_markers("\n".join(lines), "S001", "测试书")

    def test_copyright_and_preface_skipped(self):
        book = self._book(["版权信息", "序", "第1章", "第2章"])
        self.assertEqual(front_matter_chapters(book), {"C001", "C002"})

    def test_xulun_is_not_front_matter(self):
        """「序论：善者因之」是正文论证（S003 真实章名），不得误杀。"""
        book = self._book(["序论：善者因之", "四业通商与富国富家"])
        self.assertEqual(front_matter_chapters(book), set())

    def test_translator_preface_skipped(self):
        book = self._book(["译者序", "第1章"])
        self.assertEqual(front_matter_chapters(book), {"C001"})

    def test_recommendation_blocks_skipped(self):
        book = self._book(["名人推荐", "内容简介", "第1章"])
        self.assertEqual(front_matter_chapters(book), {"C001", "C002"})

    def test_session_skips_front_matter(self):
        """含前言的书：默认跳过，--include-front-matter 才读。"""
        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "p", "前言书")
            session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
            text = (
                "<!-- S900#C001 -->\n# 版权信息\n\n"
                "<!-- S900#C001-P0001 -->\nISBN 978-7-000-00000-0\n\n"
                "<!-- S900#C002 -->\n# 第一章 事实\n\n"
                "<!-- S900#C002-P0001 -->\n事实：作者在第一章给出结论。\n\n"
                "<!-- S900#C002-P0002 -->\n第二章还有佐证内容。\n"
            )
            session.prepare(text, title="前言书")
            progress = session.read()
            self.assertEqual(progress["completed_chapters"], ["C002"],
                             "版权页应被跳过")

    def test_include_front_matter_reads_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "p", "前言书")
            session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
            text = (
                "<!-- S900#C001 -->\n# 版权信息\n\n"
                "<!-- S900#C001-P0001 -->\nISBN 978-7-000-00000-0\n\n"
                "<!-- S900#C002 -->\n# 第一章 事实\n\n"
                "<!-- S900#C002-P0001 -->\n事实：作者在第一章给出结论。\n"
            )
            session.prepare(text, title="前言书")
            progress = session.read(skip_front_matter=False)
            self.assertEqual(sorted(progress["completed_chapters"]), ["C001", "C002"],
                             progress)

    @unittest.skipUnless((REPO / "project" / "investing").exists(), "real data gitignored")
    def test_real_s001_identifies_front_matter(self):
        from funnelread.core.prepare import from_markers

        extract = REPO / "project" / "investing" / "extracted" / "epub-livermore"
        manifest = json.loads((extract / "manifest.json").read_text(encoding="utf-8"))
        book = from_markers((extract / "content.md").read_text(encoding="utf-8"),
                            manifest["source_id"], manifest.get("title", ""))
        skipped = front_matter_chapters(book)
        self.assertIn("C002", skipped)   # 版权信息
        self.assertEqual(len(skipped), 2)


if __name__ == "__main__":
    unittest.main()
