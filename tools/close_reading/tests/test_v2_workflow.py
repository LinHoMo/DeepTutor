"""P0–P3 新能力测试：runner 解析、增量重读、修订闭环、多书整合、完成度报告。"""

import json
import tempfile
import unittest
from pathlib import Path

from funnelread.engine.multi import MergeError, build_multi
from funnelread.engine.session import ReadingSession
from funnelread.projects.personal import create_project, load_project
from funnelread.readers import DeterministicReader
from funnelread.runners import RunnerError, resolve_runner

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "plain-text" / "book.md"


def _project(tmp: Path):
    proj = create_project(tmp / "p", "夹具书")
    session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
    session.prepare(FIXTURE.read_text(encoding="utf-8"), title="夹具书")
    return proj, session


class RunnerResolutionTests(unittest.TestCase):
    def test_builtin_deterministic(self):
        reader = resolve_runner("builtin:deterministic")
        self.assertTrue(hasattr(reader, "read_chapter"))

    def test_builtin_manual_wraps_agent_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            reader = resolve_runner("builtin:manual", workdir=Path(tmp))
            self.assertTrue(hasattr(reader, "read_chapter"))

    def test_module_function_spec(self):
        reader = resolve_runner("funnelread.readers.deterministic:DeterministicReader")
        self.assertTrue(hasattr(reader, "read_chapter"))

    def test_empty_spec_fails_loud(self):
        with self.assertRaises(RunnerError):
            resolve_runner("")

    def test_unknown_builtin_fails_loud(self):
        with self.assertRaises(RunnerError):
            resolve_runner("builtin:nope")

    def test_missing_module_fails_loud(self):
        with self.assertRaises(RunnerError):
            resolve_runner("no_such_module_xyz:fn")

    def test_cli_llm_reports_missing_config_not_silent(self):
        """cli_llm 缺配置必须报错，不能静默退回确定性读取。"""
        with tempfile.TemporaryDirectory() as tmp:
            reader = resolve_runner("builtin:cli_llm", project_config={}, workdir=Path(tmp))
            with self.assertRaises(RuntimeError) as ctx:
                reader.read_chapter.__self__ if False else None
                from funnelread.engine.port import ReadingTask

                reader.read_chapter(ReadingTask("S900", "C001", "t", "x"))
            self.assertIn("未配置", str(ctx.exception))


class IncrementalReadTests(unittest.TestCase):
    def test_only_chapters_keeps_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            before = {p.name: p.stat().st_mtime_ns for p in
                      (session.reading_dir / "briefs").glob("*.json")}
            session.read(only_chapters=["C002"])
            after = {p.name: p.stat().st_mtime_ns for p in
                     (session.reading_dir / "briefs").glob("*.json")}
            self.assertEqual(set(before), set(after), "增量重读不应删除其他章节简报")
            # 只有 C002 被重写
            changed = [n for n in before if after.get(n) != before[n]]
            self.assertEqual(changed, ["C002.json"])

    def test_unknown_chapter_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            _proj, session = _project(Path(tmp))
            with self.assertRaises(KeyError):
                session.read(only_chapters=["C999"])


class ReleaseIdempotencyTests(unittest.TestCase):
    def test_same_asset_does_not_create_new_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            session.assemble(session.merge())
            first = session.release()
            second = session.release()
            self.assertEqual(first["version"], second["version"])
            self.assertTrue(second.get("unchanged"))


class ReviseTests(unittest.TestCase):
    def test_patch_applies_and_gates(self):
        from funnelread.engine.revise import apply_patch

        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            asset = session.assemble(session.merge())
            aid = asset["core_arguments"][0]["argument_id"]
            refs = asset["core_arguments"][0]["source_refs"]
            patch = Path(tmp) / "patch.json"
            patch.write_text(json.dumps({
                "source_id": "S900", "reason": "测试修订",
                "update_arguments": [{"argument_id": aid,
                                      "argument": "修订后的主张文本。",
                                      "source_refs": refs}],
            }, ensure_ascii=False), encoding="utf-8")
            result = apply_patch(proj, "S900", patch, session=session)
            self.assertTrue(result["changed"])
            self.assertTrue(result["gates_ok"])
            saved = json.loads(proj.asset_path("S900").read_text(encoding="utf-8"))
            self.assertEqual(saved["core_arguments"][0]["argument"], "修订后的主张文本。")

    def test_bad_patch_rolls_back(self):
        from funnelread.engine.revise import ReviseError, apply_patch

        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            session.assemble(session.merge())
            before = proj.asset_path("S900").read_bytes()
            patch = Path(tmp) / "patch.json"
            patch.write_text(json.dumps({
                "update_arguments": [{"argument_id": "S900-A01",
                                      "source_refs": ["S900#C001-P0099"]}],
            }, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ReviseError):
                apply_patch(proj, "S900", patch, session=session)
            self.assertEqual(proj.asset_path("S900").read_bytes(), before, "失败必须回滚")


class MultiBookTests(unittest.TestCase):
    def _asset(self, sid, arguments):
        return {
            "metadata": {"title": sid, "source_ids": [sid], "extraction_status": "complete",
                         "reading_contract": {"scope": "full"}},
            "core_topic": {"question": f"{sid} 的问题", "conclusion": "", "source_refs": []},
            "core_arguments": arguments,
        }

    def test_requires_two_sources(self):
        with self.assertRaises(MergeError):
            build_multi({"S001": self._asset("S001", [])})

    def test_arguments_copied_verbatim(self):
        args = [{"argument_id": "S001-A01", "argument": "止损是第一要义。",
                 "source_refs": ["S001#C001-P0001"], "evidence": []}]
        merged = build_multi({
            "S001": self._asset("S001", args),
            "S002": self._asset("S002", [{"argument_id": "S002-A01",
                                          "argument": "完全不同的观点内容。",
                                          "source_refs": ["S002#C001-P0001"], "evidence": []}]),
        })
        doc = merged["documents"][0]
        self.assertEqual(doc["core_arguments"][0]["argument"], "止损是第一要义。")

    def test_no_consensus_is_reported_honestly(self):
        merged = build_multi({
            "S001": self._asset("S001", [{"argument_id": "S001-A01", "argument": "止损是第一要义。",
                                          "source_refs": ["S001#C001-P0001"], "evidence": []}]),
            "S002": self._asset("S002", [{"argument_id": "S002-A01", "argument": "完全不同的观点内容。",
                                          "source_refs": ["S002#C001-P0001"], "evidence": []}]),
        })
        self.assertEqual(merged["consensus_lib"], [])
        self.assertTrue(merged["metadata"]["missing_information"], "空共识必须如实说明")

    def test_cross_source_similar_becomes_consensus(self):
        text = "止损是交易的第一要义，先保住本金再谈盈利。"
        merged = build_multi({
            "S001": self._asset("S001", [{"argument_id": "S001-A01", "argument": text,
                                          "source_refs": ["S001#C001-P0001"], "evidence": []}]),
            "S002": self._asset("S002", [{"argument_id": "S002-A01", "argument": text,
                                          "source_refs": ["S002#C001-P0001"], "evidence": []}]),
        })
        self.assertEqual(len(merged["consensus_lib"]), 1)
        self.assertEqual(merged["consensus_lib"][0]["independence"], "独立验证")


class CompletionReportTests(unittest.TestCase):
    def test_report_on_fresh_project(self):
        from funnelread.reports import build_report, render_text

        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            session.assemble(session.merge())
            session.gate("standard")
            report = build_report(proj)
            self.assertEqual(report["project"], "夹具书")
            source = report["sources"][0]
            self.assertGreater(source["arguments"], 0)
            self.assertTrue(source["gates"], "应读到新布局的门禁记录")
            text = render_text(report)
            self.assertIn("完成度报告", text)

    def test_empty_project_reports_next_step(self):
        from funnelread.reports import build_report

        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "empty", "空项目")
            report = build_report(proj)
            self.assertEqual(report["sources"], [])


if __name__ == "__main__":
    unittest.main()
