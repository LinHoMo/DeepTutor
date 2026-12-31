"""v2 会话与解耦测试：三种执行体走同一引擎，端到端。

真书（project/classics 提取层）测试带 skipUnless 守卫：CI 无真书数据时跳过，
本机有数据时验证 0.x 提取层的向后兼容。
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from funnelread.core.gates import gates_ok
from funnelread.engine.session import ReadingSession
from funnelread.projects.personal import create_project
from funnelread.readers import AgentReader, DeterministicReader, HumanReader

REPO = Path(__file__).resolve().parents[1]
REAL_BOOK = REPO / "project" / "classics" / "extracted" / "huozhi"
FIXTURE = REPO / "tests" / "fixtures" / "plain-text" / "book.md"


def _fixture_project(tmp: Path, name: str = "proj"):
    proj = create_project(tmp / name, "夹具书")
    text = FIXTURE.read_text(encoding="utf-8")
    session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
    session.prepare(text, title="夹具书", source_name="book.md")
    return proj, session


class TestSessionFixture(unittest.TestCase):
    def test_end_to_end_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _fixture_project(Path(tmp))
            session.read()
            merged = session.merge()
            self.assertTrue(merged["clusters"])
            asset = session.assemble(merged)
            self.assertEqual(asset["schema_version"], "1.3")
            # 少于 50 段但超过 50 字的正文，长度按字符判断。
            self.assertLess(session.book().paragraph_count(), 50)
            self.assertGreater(session.book().char_count(), 50)
            self.assertNotEqual(asset["metadata"]["extraction_status"], "insufficient")
            self.assertTrue(asset["core_arguments"])
            reports = session.gate("standard")
            self.assertTrue(gates_ok(reports),
                            [(r.name, r.violations) for r in reports if not r.ok])
            release = session.release()
            self.assertEqual(release["version"], "v1")
            best = json.loads((proj.releases_dir() / "best.json").read_text(encoding="utf-8"))
            self.assertEqual(best["books"]["S900"]["best_version"], "v1")

    def test_resume_skips_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _fixture_project(Path(tmp))
            session.read()
            count = len(session.briefs())
            # 第二次 read 不重读已完成章节
            progress = session.read()
            self.assertEqual(len(session.briefs()), count)
            self.assertEqual(len(progress["completed_chapters"]), count)

    def test_switching_reader_does_not_reuse_old_briefs(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _fixture_project(Path(tmp))
            session.read()
            calls = []

            def runner(prompt):
                calls.append(prompt["chapter_id"])
                return {"claims": [], "notes": "fake"}

            session2 = ReadingSession(proj, AgentReader(runner), "S900")
            session2.read()
            # 换了执行体：所有章节都被重读（旧简报不冒充新阅读）
            self.assertTrue(calls)
            self.assertEqual(len(calls), len(session.book().chapters))

    def test_disposition_derived_from_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _fixture_project(Path(tmp))
            session.read()
            asset = session.assemble(session.merge())
            disps = session.dispositions()
            cited = {d.chapter_id for d in disps if d.status == "read_cited"}
            # 每个 read_cited 章节都真的有资产引用
            from funnelread.engine.disposition import cited_chapters_from_asset
            self.assertEqual(cited, cited_chapters_from_asset(asset))

    def test_release_is_immutable(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _fixture_project(Path(tmp))
            session.read()
            session.assemble(session.merge())
            session.release()
            with self.assertRaises(FileExistsError):
                session.release(version="v1")


class TestDecoupling(unittest.TestCase):
    def test_agent_reader_drops_unanchored_claims(self):
        def runner(prompt):
            return {"claims": [
                {"claim": "有锚点", "source_refs": ["S900#C001-P0001"]},
                {"claim": "无锚点编造", "source_refs": []},
            ]}

        reader = AgentReader(runner)
        from funnelread.engine.port import ReadingTask
        task = ReadingTask(source_id="S900", chapter_id="C001", title="t", text="x")
        brief = reader.read_chapter(task)
        self.assertEqual(len(brief.claims), 1)
        self.assertIn("丢弃", brief.notes)

    def test_human_reader_rejects_unanchored(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws.md"
            ws.write_text(
                "### claim | 有锚点\nchapter: C001\nrefs: S900#C001-P0001\n\n"
                "### claim | 无锚点\nchapter: C001\nrefs:\n", encoding="utf-8")
            reader = HumanReader(ws)
            from funnelread.engine.port import ReadingTask
            task = ReadingTask(source_id="S900", chapter_id="C001", title="t", text="x")
            brief = reader.read_chapter(task)
            self.assertEqual(len(brief.claims), 1)
            self.assertEqual(len(reader.rejected), 1)

    def test_same_engine_three_readers(self):
        """协议是真的：三种执行体走同一会话代码路径。"""
        with tempfile.TemporaryDirectory() as tmp:
            results = []
            for i, reader in enumerate([
                DeterministicReader(claims_per_chapter=1),
                AgentReader(lambda p: {"claims": [
                    {"claim": "智能体读到的主张", "source_refs": ["S900#C001-P0001"]}]}),
                HumanReader(None),  # 无工作表 → 空简报 + notes，不崩
            ]):
                proj = create_project(Path(tmp) / f"p{i}", f"书{i}")
                text = FIXTURE.read_text(encoding="utf-8")
                session = ReadingSession(proj, reader, "S900")
                session.prepare(text, title=f"书{i}")
                session.read()
                merged = session.merge()
                asset = session.assemble(merged)
                results.append(len(asset["core_arguments"]))
            # 三种执行体都完成了全流程（HumanReader 无批注 → 0 论点但流程不崩）
            self.assertGreaterEqual(results[0], 1)
            self.assertGreaterEqual(results[1], 1)
            self.assertEqual(results[2], 0)


@unittest.skipUnless(REAL_BOOK.exists(), "real book data not present (gitignored)")
class TestRealBookCompat(unittest.TestCase):
    def test_v2_reads_v0_extracted_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "shiji", "史记·货殖列传")
            shutil.copytree(REAL_BOOK, proj.extracted_dir("S003"))
            session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S003")
            book = session.load_prepared()
            self.assertEqual(book.structure_origin, "model_section_map")
            self.assertGreaterEqual(len(book.chapters), 6)
            session.read()
            asset = session.assemble(session.merge())
            reports = session.gate("standard")
            self.assertTrue(gates_ok(reports),
                            [(r.name, r.violations) for r in reports if not r.ok])


if __name__ == "__main__":
    unittest.main()
