"""P0 三项能力测试：进度事件、成本预估、HTML 导出。"""

import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from funnelread.engine.estimate import (
    MODEL_FAMILIES,
    detect_family,
    estimate_read,
    estimate_tokens,
    load_calibration,
    record_calibration,
)
from funnelread.engine.progress import (
    CHAPTER_DONE,
    CHAPTER_FAILED,
    CHAPTER_START,
    Progress,
    console_listener,
)
from funnelread.engine.session import ReadingSession
from funnelread.projections.html_report import render_html
from funnelread.projects.personal import create_project
from funnelread.readers import BaseReader, DeterministicReader
from funnelread.engine.port import Brief, ReadingTask

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "plain-text" / "book.md"


def _project(tmp: Path):
    proj = create_project(tmp / "p", "夹具书")
    session = ReadingSession(proj, DeterministicReader(claims_per_chapter=2), "S900")
    session.prepare(FIXTURE.read_text(encoding="utf-8"), title="夹具书")
    return proj, session


class ProgressTests(unittest.TestCase):
    def test_events_emitted_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            _proj, session = _project(Path(tmp))
            events = []
            tracker = Progress(source_id="S900")
            tracker.subscribe(events.append)
            session.read(progress=tracker)
            kinds = [e["kind"] for e in events]
            self.assertEqual(kinds.count(CHAPTER_START), 3)
            self.assertEqual(kinds.count(CHAPTER_DONE), 3)
            # 开始必须在完成之前
            self.assertEqual(kinds[0], CHAPTER_START)
            self.assertEqual(kinds[-1], CHAPTER_DONE)
            self.assertEqual(tracker.completed, 3)
            self.assertEqual(tracker.percent, 100.0)

    def test_listener_failure_does_not_break_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            _proj, session = _project(Path(tmp))
            tracker = Progress(source_id="S900")

            def broken(event):
                raise RuntimeError("订阅者炸了")

            tracker.subscribe(broken)
            session.read(progress=tracker)   # 不应抛出
            self.assertEqual(tracker.completed, 3)

    def test_failed_chapter_is_counted_not_fatal(self):
        class ExplodingReader(BaseReader):
            def read_chapter(self, task: ReadingTask) -> Brief:
                if task.chapter_id == "C002":
                    raise RuntimeError("模拟单章失败")
                return Brief(chapter_id=task.chapter_id,
                             claims=[{"claim": "x", "source_refs": [f"S900#{task.chapter_id}-P0001"]}])

        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "p", "夹具书")
            session = ReadingSession(proj, ExplodingReader(), "S900")
            session.prepare(FIXTURE.read_text(encoding="utf-8"), title="夹具书")
            tracker = Progress(source_id="S900")
            events = []
            tracker.subscribe(events.append)
            session.read(progress=tracker)
            self.assertEqual(tracker.failed, 1)
            self.assertEqual(tracker.completed, 2)
            self.assertIn(CHAPTER_FAILED, [e["kind"] for e in events])
            # 失败的章不写简报，其余照常
            self.assertEqual(len(session.briefs()), 2)

    def test_console_listener_renders(self):
        stream = io.StringIO()
        listener = console_listener(stream)
        listener({"kind": CHAPTER_START, "completed": 0, "total": 3,
                  "chapter_id": "C001", "title": "第一章"})
        listener({"kind": CHAPTER_DONE, "completed": 1, "total": 3,
                  "chapter_id": "C001", "claims": 4, "elapsed": 1.2})
        text = stream.getvalue()
        self.assertIn("精读 C001", text)
        self.assertIn("完成 C001", text)
        self.assertIn("4 条 claim", text)


class EstimateTests(unittest.TestCase):
    def test_token_estimate_cjk_and_english(self):
        self.assertGreater(estimate_tokens("这是一段中文文本"), 3)
        self.assertGreater(estimate_tokens("this is english text"), 3)

    def test_family_detection(self):
        self.assertEqual(detect_family("deepseek-chat"), "deepseek")
        self.assertEqual(detect_family("claude-3-5-sonnet"), "claude")
        self.assertEqual(detect_family("gpt-4o"), "gpt")
        self.assertEqual(detect_family("unknown-model"), "deepseek")

    def test_estimate_scales_with_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, _session = _project(Path(tmp))
            est = estimate_read(proj, "S900", model="deepseek-chat")
            self.assertEqual(est.chapters, 3)
            self.assertGreater(est.input_tokens, 0)
            self.assertGreater(est.seconds, 0)
            self.assertLess(est.low_seconds, est.high_seconds)

    def test_only_chapters_narrows_estimate(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, _session = _project(Path(tmp))
            full = estimate_read(proj, "S900")
            part = estimate_read(proj, "S900", only_chapters=["C001"])
            self.assertEqual(part.chapters, 1)
            self.assertLess(part.input_tokens, full.input_tokens)

    def test_calibration_overrides_default_speed(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, _session = _project(Path(tmp))
            base = estimate_read(proj, "S900")
            slow = estimate_read(proj, "S900", calibration={"tps": 10})
            self.assertTrue(slow.calibrated)
            self.assertGreater(slow.seconds, base.seconds)

    def test_calibration_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, _session = _project(Path(tmp))
            self.assertEqual(load_calibration(proj), {})
            record_calibration(proj, tokens=1000, seconds=10)
            data = load_calibration(proj)
            self.assertAlmostEqual(data["tps"], 100.0, places=1)
            record_calibration(proj, tokens=1000, seconds=10)
            self.assertEqual(data["samples"], 1)
            self.assertGreater(load_calibration(proj)["samples"], 1)

    def test_all_families_have_prices(self):
        for name, spec in MODEL_FAMILIES.items():
            self.assertIn("tps", spec, name)
            self.assertIn("in_price", spec, name)
            self.assertIn("out_price", spec, name)


class HtmlReportTests(unittest.TestCase):
    def test_self_contained_no_external_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            session.assemble(session.merge())
            result = render_html(proj, "S900")
            doc = Path(result["path"]).read_text(encoding="utf-8")
            self.assertEqual(re.findall(r'(?:src|href)="https?://', doc), [],
                             "HTML 必须自包含，不得引用外部资源")
            self.assertNotIn("@import", doc)
            self.assertIn("<style>", doc)

    def test_renders_arguments_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            asset = session.assemble(session.merge())
            result = render_html(proj, "S900")
            doc = Path(result["path"]).read_text(encoding="utf-8")
            self.assertEqual(doc.count('class="arg"'), len(asset["core_arguments"]))
            self.assertIn("<details>", doc)
            self.assertIn("S900#C001-P0001", doc)

    def test_escapes_html_injection(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            asset = session.assemble(session.merge())
            asset["core_arguments"][0]["argument"] = '<script>alert("x")</script>'
            proj.asset_path("S900").write_text(
                json.dumps(asset, ensure_ascii=False), encoding="utf-8")
            doc = Path(render_html(proj, "S900")["path"]).read_text(encoding="utf-8")
            self.assertNotIn("<script>alert", doc)
            self.assertIn("&lt;script&gt;", doc)

    def test_missing_asset_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = create_project(Path(tmp) / "p", "空")
            with self.assertRaises(FileNotFoundError):
                render_html(proj, "S900")

    def test_registers_store_pointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj, session = _project(Path(tmp))
            session.read()
            session.assemble(session.merge())
            result = render_html(proj, "S900")
            link = proj.store.links / "S900" / "report.html"
            self.assertEqual(proj.store.resolve(link), Path(result["path"]).read_bytes())


@unittest.skipUnless((REPO / "project" / "classics" / "single").exists(),
                     "real book data not present (gitignored)")
class RealBookHtmlTests(unittest.TestCase):
    def test_renders_real_asset(self):
        from funnelread.projects import load_project

        proj = load_project(REPO / "project" / "classics")
        result = render_html(proj, "S003")
        doc = Path(result["path"]).read_text(encoding="utf-8")
        self.assertGreater(result["bytes"], 5000)
        self.assertGreaterEqual(doc.count('class="arg"'), 5)
        self.assertEqual(re.findall(r'(?:src|href)="https?://', doc), [])


if __name__ == "__main__":
    unittest.main()
