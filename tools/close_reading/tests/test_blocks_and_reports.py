#!/usr/bin/env python3
"""共用解析库、报告历史与结构门禁的回归测试。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"
sys.path.insert(0, str(SCRIPTS))

from lib.blocks import format_paragraph_ref, load_paragraphs, parse_paragraph_ref, split_pages, tail_page  # noqa: E402
from lib.reports import write_json  # noqa: E402
from export.run_checks import empty_asset_gate, structural_gate  # noqa: E402


CONTENT = """<!-- S001#C001 -->
<!-- Page 12 -->
# 第一章
<!-- S001#C001-P0001 -->
<!-- pages: 12 -->
第一段正文。
<!-- Page 13 -->
<!-- S001#C002 -->
# 第二章
<!-- S001#C002-P0001 -->
<!-- pages: 13 -->
第二段正文。
"""


class BlockTests(unittest.TestCase):
    def test_ref_round_trip(self):
        self.assertEqual(format_paragraph_ref("S002", "C004", 7), "S002#C004-P0007")
        self.assertEqual(parse_paragraph_ref("S002#C004-P0007"), ("S002", "C004", 7))
        self.assertIsNone(parse_paragraph_ref("S002#C4-P7"))

    def test_page_marker_belongs_to_next_page(self):
        segments = split_pages("甲\n<!-- Page 120 -->\n乙\n<!-- Page 121 -->\n丙")
        self.assertEqual([segment.page for segment in segments], [-1, 120, 121])
        # 段尾文字属于下一页的上一页
        self.assertEqual(tail_page(segments, 0), 119)
        self.assertEqual(tail_page(segments, 1), 120)
        self.assertEqual(tail_page(segments, 2), 121)

    def test_paragraph_text_and_pages(self):
        paragraphs, by_page = load_paragraphs(CONTENT)
        self.assertEqual(paragraphs["S001#C001-P0001"], "第一段正文。")
        self.assertEqual(paragraphs["S001#C002-P0001"], "第二段正文。")
        self.assertIn("第一段正文。", by_page["12"])
        self.assertIn("第二段正文。", by_page["13"])

    def test_chapter_heading_does_not_leak_into_paragraph(self):
        paragraphs, _ = load_paragraphs(CONTENT)
        for text in paragraphs.values():
            self.assertNotIn("章", text)


class ReportHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "quality" / "report.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_history_keeps_previous_versions(self):
        write_json(self.path, {"n": 1})
        write_json(self.path, {"n": 2})
        write_json(self.path, {"n": 3})
        history = sorted((self.path.parent / "history").glob("report-*.json"))
        self.assertEqual(len(history), 3)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["n"], 3)

    def test_identical_content_is_not_archived_twice(self):
        write_json(self.path, {"n": 1})
        write_json(self.path, {"n": 1})
        history = sorted((self.path.parent / "history").glob("report-*.json"))
        self.assertEqual(len(history), 1)

    def test_prune_history_keeps_only_recent_copies(self):
        """quality/history 不得无上限增长；release 里的不可变快照不受影响。"""
        from lib.reports import prune_history, snapshot

        quality = self.path.parent
        for n in range(6):
            write_json(self.path, {"n": n})
            snapshot(quality, f"pre-2026010{n}T000000Z")
        release_copy = quality.parent / "reanalysis" / "releases" / "S900" / "v1-quality"
        release_copy.mkdir(parents=True)
        (release_copy / "report.json").write_text('{"immutable": true}', encoding="utf-8")

        removed = prune_history(quality, 2)
        self.assertTrue(removed)
        self.assertEqual(len(list((quality / "history").glob("pre-*"))), 2)
        self.assertEqual(len(list((quality / "history").glob("report-*.json"))), 2)
        # 保留的是最新的两份
        self.assertEqual(
            sorted(p.name for p in (quality / "history").glob("pre-*")),
            ["pre-20260104T000000Z", "pre-20260105T000000Z"],
        )
        self.assertTrue((release_copy / "report.json").is_file())
        # keep=0 表示不裁剪
        self.assertEqual(prune_history(quality, 0), [])


class StructuralGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.extracted = self.root / "extracted" / "book"
        self.extracted.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, manifest: dict, quality: dict) -> None:
        (self.extracted / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        (self.extracted / "quality.json").write_text(json.dumps(quality, ensure_ascii=False), encoding="utf-8")

    def test_missing_extraction_provenance_fails(self):
        self._write(
            {"source_id": "S001", "source_sha256": "AB"},
            {"status": "warning", "chapters_without_pages": [], "page_attribution": "complete"},
        )
        result = structural_gate(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("extraction.backend" in line for line in result["tail"]))

    def test_missing_pages_and_blocked_status_fail(self):
        self._write(
            {"source_id": "S001", "source_sha256": "AB", "extraction": {"backend": "text"}},
            {"status": "blocked", "chapters_without_pages": ["C001"], "page_attribution": "partial"},
        )
        result = structural_gate(self.root)
        self.assertFalse(result["ok"])
        texts = " ".join(result["tail"])
        self.assertIn("缺页码归属", texts)
        self.assertIn("blocked", texts)

    def test_lost_page_attribution_fails(self):
        """全书页号丢失时 chapters_without_pages 可能为空，必须靠 page_attribution 拦下。"""
        self._write(
            {"source_id": "S001", "source_sha256": "AB", "extraction": {"backend": "vision"}},
            {"status": "warning", "chapters_without_pages": [], "page_attribution": "none"},
        )
        result = structural_gate(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("page_attribution = none" in line for line in result["tail"]))

    def test_missing_attribution_field_fails(self):
        self._write(
            {"source_id": "S001", "source_sha256": "AB", "extraction": {"backend": "vision"}},
            {"status": "warning", "chapters_without_pages": []},
        )
        result = structural_gate(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("page_attribution" in line for line in result["tail"]))

    def test_complete_record_passes(self):
        self._write(
            {
                "source_id": "S001",
                "source_sha256": "AB",
                "extraction": {
                    "backend": "vision",
                    "provenance_version": "1.1",
                    "reproducible": False,
                    "benchmark": {"file": "quality/engine-benchmark.json"},
                },
            },
            {"status": "warning", "chapters_without_pages": [], "page_attribution": "complete"},
        )
        result = structural_gate(self.root)
        self.assertTrue(result["ok"], result["tail"])

    def test_plain_text_backend_passes_without_pages(self):
        """纯文本没有页码，但来源与正文层都登记清楚，不得被当成来源不明。"""
        self._write(
            {
                "source_id": "S900",
                "source_sha256": "AB",
                "source_kind": "input_file",
                "extraction": {"backend": "text", "tool": "markdown"},
            },
            {"status": "warning", "chapters_without_pages": [], "page_attribution": "not_applicable"},
        )
        result = structural_gate(self.root)
        self.assertTrue(result["ok"], result["tail"])

    def test_vision_without_provenance_fails(self):
        """视觉转录不可原样重跑：没登记缺什么、又没换引擎对照，必须拦下。"""
        self._write(
            {"source_id": "S001", "source_sha256": "AB", "extraction": {"backend": "vision"}},
            {"status": "warning", "chapters_without_pages": [], "page_attribution": "complete"},
        )
        result = structural_gate(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("provenance_version" in line for line in result["tail"]))


class ExtractPdfVisionTests(unittest.TestCase):
    def test_vision_backend_records_provenance_without_markdown(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        pdf = root / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        report = root / "extract.json"
        markdown = root / "content.md"
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "ingest" / "extract_pdf.py"),
                str(pdf),
                "--output",
                str(markdown),
                "--report",
                str(report),
                "--backend",
                "vision",
                "--note",
                "test",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(payload["backend"], "vision")
        self.assertEqual(payload["tool"], "model vision transcription")
        self.assertFalse(markdown.exists())


class EmptyAssetGateTest(unittest.TestCase):
    """零资产目录不能让 standard/audit 假装全绿。"""

    def test_core_allows_empty_assets(self):
        self.assertIsNone(empty_asset_gate(0, [], False))

    def test_standard_blocks_empty_assets_by_default(self):
        gate = empty_asset_gate(1, [], False)
        self.assertIsNotNone(gate)
        self.assertFalse(gate["ok"])
        self.assertIn("--allow-empty-assets", "\n".join(gate["tail"]))

    def test_explicit_flag_allows_structural_smoke(self):
        self.assertIsNone(empty_asset_gate(2, [], True))


if __name__ == "__main__":
    unittest.main()
