"""可续跑提取的回归：分段规划、参数指纹与拼接范围（不调用真实 PDF 引擎）。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from ingest import extract_pdf_resumable as resumable  # noqa: E402
from ingest.extract_pdf_resumable import (  # noqa: E402
    assemble,
    meta_path,
    part_fingerprint,
    part_is_current,
    part_paths,
    ranges,
)


class ResumableExtractTests(unittest.TestCase):
    def test_ranges_cover_all_pages_once(self):
        self.assertEqual(ranges(10, 3), [(1, 3), (4, 6), (7, 9), (10, 10)])
        self.assertEqual(ranges(7, 20), [(1, 7)])

    def test_part_paths_are_zero_padded(self):
        md, report = part_paths(Path("work"), 7, 26)
        self.assertEqual(md.name, "p0007-0026.md")
        self.assertEqual(report.name, "p0007-0026.json")

    def test_missing_pages_only_reported_inside_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            (workdir / "parts").mkdir()
            (workdir / "parts" / "p0023-0025.md").write_text(
                "<!-- Page 23 -->\n甲\n<!-- Page 25 -->\n乙\n", encoding="utf-8"
            )
            scoped = assemble(workdir, workdir / "out.md", 23, 25)
            self.assertEqual(scoped["missing_pages"], [24])
            self.assertEqual(scoped["pages_with_markers"], 2)
            whole = assemble(workdir, workdir / "out2.md", 1, 25)
            self.assertEqual(len(whole["missing_pages"]), 23)


class PartFingerprintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workdir = Path(self.tmp.name)
        (self.workdir / "parts").mkdir()
        self.params = {"dpi": 200, "lang": "chi_sim+eng", "tessdata_dir": ""}

    def _write_part(self, start, end, fingerprint, body="<!-- Page 23 -->\n甲\n"):
        md, _ = part_paths(self.workdir, start, end)
        md.write_text(body, encoding="utf-8", newline="\n")
        meta_path(self.workdir, start, end).write_text(
            json.dumps({"fingerprint": fingerprint}), encoding="utf-8", newline="\n"
        )
        return md

    def test_fingerprint_covers_pdf_backend_params_and_range(self):
        base = part_fingerprint("AA", "ocr", 1, 20, self.params)
        self.assertNotEqual(base, part_fingerprint("BB", "ocr", 1, 20, self.params))
        self.assertNotEqual(base, part_fingerprint("AA", "docling", 1, 20, self.params))
        self.assertNotEqual(base, part_fingerprint("AA", "ocr", 1, 21, self.params))
        self.assertNotEqual(base, part_fingerprint("AA", "ocr", 1, 20, {**self.params, "dpi": 300}))
        self.assertNotEqual(base, part_fingerprint("AA", "ocr", 1, 20, {**self.params, "lang": "eng"}))
        self.assertEqual(base, part_fingerprint("AA", "ocr", 1, 20, dict(self.params)))

    def test_existing_nonempty_part_without_fingerprint_is_not_reused(self):
        md, _ = part_paths(self.workdir, 1, 20)
        md.write_text("<!-- Page 1 -->\n甲\n", encoding="utf-8")
        current, reason = part_is_current(self.workdir, 1, 20, "expected")
        self.assertFalse(current)
        self.assertIn("指纹", reason)

    def test_mismatched_fingerprint_forces_reextract(self):
        self._write_part(1, 20, "old-fingerprint")
        current, reason = part_is_current(self.workdir, 1, 20, "new-fingerprint")
        self.assertFalse(current)
        self.assertIn("不匹配", reason)

    def test_matching_fingerprint_is_reused(self):
        self._write_part(1, 20, "same")
        self.assertEqual(part_is_current(self.workdir, 1, 20, "same"), (True, ""))

    def test_empty_part_is_not_reused(self):
        md = self._write_part(1, 20, "same", body="")
        self.assertEqual(md.stat().st_size, 0)
        self.assertFalse(part_is_current(self.workdir, 1, 20, "same")[0])

    def test_run_part_records_fingerprint_on_success(self):
        pdf = self.workdir / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")

        def fake_run(command, **kwargs):
            md = Path(command[command.index("--output") + 1])
            md.write_text("<!-- Page 1 -->\n甲\n", encoding="utf-8", newline="\n")
            self.assertEqual(kwargs["encoding"], "utf-8")
            self.assertEqual(kwargs["env"]["PYTHONIOENCODING"], "utf-8")
            return subprocess.CompletedProcess(command, 0, "ok", "")

        with mock.patch.object(resumable.subprocess, "run", side_effect=fake_run):
            result = resumable.run_part(pdf, self.workdir, 1, 20, "ocr", [], "fp-1", self.params)
        self.assertEqual(result["status"], "completed")
        data = json.loads(meta_path(self.workdir, 1, 20).read_text(encoding="utf-8"))
        self.assertEqual(data["fingerprint"], "fp-1")
        self.assertEqual(data["params"]["dpi"], 200)

    def test_failed_part_leaves_no_half_product(self):
        pdf = self.workdir / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        self._write_part(1, 20, "stale")

        def fake_run(command, **kwargs):
            return subprocess.CompletedProcess(command, 2, "", "扫描件，正文不可用")

        with mock.patch.object(resumable.subprocess, "run", side_effect=fake_run):
            result = resumable.run_part(pdf, self.workdir, 1, 20, "text", [], "fp-2", {})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["chars"], 0)
        self.assertFalse(part_paths(self.workdir, 1, 20)[0].exists())
        self.assertFalse(meta_path(self.workdir, 1, 20).exists())
        self.assertIn("扫描件", result["stderr_tail"][-1])


class AssembleScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workdir = Path(self.tmp.name)
        (self.workdir / "parts").mkdir()

    def _part(self, start, end, pages):
        md, _ = part_paths(self.workdir, start, end)
        body = "\n".join(f"<!-- Page {page} -->\n第{page}页正文" for page in pages)
        md.write_text(body + "\n", encoding="utf-8", newline="\n")

    def test_only_planned_parts_are_assembled(self):
        # 上一次按 20 页分段留下的产物，不能被本次 10 页分段混拼进来
        self._part(1, 20, range(1, 21))
        self._part(1, 10, range(1, 11))
        self._part(11, 20, range(11, 21))
        out = self.workdir / "out.md"
        result = assemble(self.workdir, out, 1, 20, [(1, 10), (11, 20)])
        text = out.read_text(encoding="utf-8")
        self.assertEqual(result["parts_planned"], 2)
        self.assertEqual(result["parts_used"], 2)
        self.assertEqual(result["missing_pages"], [])
        self.assertEqual(text.count("<!-- Page 1 -->"), 1)
        self.assertEqual(len(re.findall(r"<!-- Page \d+ -->", text)), 20)

    def test_changed_chunk_size_does_not_duplicate_pages(self):
        self._part(23, 42, range(23, 43))
        self._part(23, 32, range(23, 33))
        out = self.workdir / "out.md"
        assemble(self.workdir, out, 23, 32, [(23, 32)])
        text = out.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"<!-- Page \d+ -->", text)), 10)
        self.assertNotIn("<!-- Page 33 -->", text)

    def test_missing_planned_part_is_reported_not_silently_dropped(self):
        self._part(1, 10, range(1, 11))
        result = assemble(self.workdir, self.workdir / "out.md", 1, 20, [(1, 10), (11, 20)])
        self.assertEqual(result["parts_used"], 1)
        self.assertEqual(result["missing_pages"], list(range(11, 21)))

    def test_output_uses_lf(self):
        self._part(1, 2, [1, 2])
        out = self.workdir / "out.md"
        assemble(self.workdir, out, 1, 2, [(1, 2)])
        self.assertNotIn(b"\r\n", out.read_bytes())


if __name__ == "__main__":
    unittest.main()
