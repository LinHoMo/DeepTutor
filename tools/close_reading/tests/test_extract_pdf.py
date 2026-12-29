#!/usr/bin/env python3
"""extract_pdf 回归：页号标注、docling 相对页号、相邻重复段落、OCR 失败与编码契约。"""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "funnelread" / "toolchain"))

from ingest import extract_pdf  # noqa: E402
from ingest.extract_pdf import dedupe_adjacent_blocks, normalize_docling_pages, parse_range, render_markdown  # noqa: E402


class RenderMarkdownTests(unittest.TestCase):
    def test_page_labels_use_physical_page_numbers(self):
        output = render_markdown(["甲", "乙"], first=145)
        self.assertTrue(output.startswith("<!-- Page 145 -->"))
        self.assertIn("<!-- Page 146 -->", output)
        self.assertNotIn("<!-- Page 1 -->", output)

    def test_default_starts_at_one(self):
        self.assertTrue(render_markdown(["甲"]).startswith("<!-- Page 1 -->"))

    def test_empty_page_keeps_its_marker(self):
        output = render_markdown(["", "乙"], first=10)
        self.assertIn("<!-- Page 10 -->", output)
        self.assertIn("<!-- Page 11 -->", output)


class NormalizeDoclingPagesTests(unittest.TestCase):
    def test_relative_numbering_is_shifted(self):
        pages, mode = normalize_docling_pages({1: "甲", 2: "乙"}, first=145, last=146)
        self.assertEqual(mode, "relative_shifted")
        self.assertEqual(set(pages), {145, 146})

    def test_absolute_numbering_is_kept(self):
        pages, mode = normalize_docling_pages({145: "甲", 146: "乙"}, first=145, last=146)
        self.assertEqual(mode, "absolute")
        self.assertEqual(set(pages), {145, 146})

    def test_full_document_request_keeps_numbers(self):
        pages, mode = normalize_docling_pages({1: "甲", 259: "乙"}, first=1, last=259)
        self.assertEqual(mode, "absolute")
        self.assertEqual(set(pages), {1, 259})

    def test_relative_and_out_of_span_is_not_shifted(self):
        # 页号超出请求范围长度，说明本来就是绝对编号
        pages, mode = normalize_docling_pages({145: "甲"}, first=100, last=110)
        self.assertEqual(mode, "absolute")

    def test_empty_pages(self):
        pages, mode = normalize_docling_pages({}, first=5, last=6)
        self.assertEqual((pages, mode), ({}, "empty"))


class DedupeTests(unittest.TestCase):
    def test_adjacent_long_duplicate_line_is_removed(self):
        block = "这是一段足够长的正文，用来触发去重阈值，避免误删短句。"
        pages, removed = dedupe_adjacent_blocks([f"{block}\n{block}\n后续段落"])
        self.assertEqual(removed, 1)
        self.assertEqual(pages[0].count("这是一段足够长的正文"), 1)
        self.assertIn("后续段落", pages[0])

    def test_duplicate_separated_by_blank_line_is_kept(self):
        block = "这是一段足够长的正文，中间隔了空行就不算相邻，可能是作者有意的重复。"
        pages, removed = dedupe_adjacent_blocks([f"{block}\n\n{block}"])
        self.assertEqual(removed, 0)

    def test_short_repeated_line_is_kept(self):
        pages, removed = dedupe_adjacent_blocks(["是的。\n是的。"])
        self.assertEqual(removed, 0)

    def test_multiple_pages_are_processed_independently(self):
        block = "跨页重复的长段落不会因为落在不同页而被删除，这里只处理页内相邻重复。"
        pages, removed = dedupe_adjacent_blocks([block, block])
        self.assertEqual(removed, 0)
        self.assertEqual(len(pages), 2)


class ParseRangeTests(unittest.TestCase):
    def test_single_page(self):
        self.assertEqual(parse_range("7", 100), (7, 7))

    def test_range_is_clamped_by_total(self):
        self.assertEqual(parse_range("150-300", 259), (150, 259))

    def test_no_total_needs_explicit_range(self):
        with self.assertRaises(SystemExit):
            parse_range(None, None)

    def test_explicit_range_without_total_is_allowed(self):
        self.assertEqual(parse_range("3-9", None), (3, 9))


class Utf8SubprocessContractTests(unittest.TestCase):
    """父进程必须显式按 UTF-8 解码子进程输出，不能交给 locale（中文 Windows 是 GBK）。"""

    def test_run_utf8_pins_encoding_and_child_env(self):
        with mock.patch.object(extract_pdf.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess(["x"], 0, "甲", "")
            extract_pdf.run_utf8(["x"])
        kwargs = run.call_args.kwargs
        self.assertTrue(kwargs["text"])
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "replace")
        self.assertEqual(kwargs["env"]["PYTHONIOENCODING"], "utf-8")


class PdfPageCountTests(unittest.TestCase):
    def test_pages_field_is_read_without_extracting_the_book(self):
        with mock.patch.object(extract_pdf.shutil, "which", return_value="/usr/bin/pdfinfo"), \
                mock.patch.object(extract_pdf, "run_utf8") as run:
            run.return_value = subprocess.CompletedProcess(["pdfinfo"], 0, "Title: x\nPages:          259\n", "")
            self.assertEqual(extract_pdf.pdf_page_count(Path("book.pdf")), 259)
        self.assertEqual(len(run.call_args.args[0]), 2)  # 只问页数，不提取正文

    def test_missing_tool_or_failure_returns_none(self):
        with mock.patch.object(extract_pdf.shutil, "which", return_value=None):
            self.assertIsNone(extract_pdf.pdf_page_count(Path("book.pdf")))
        with mock.patch.object(extract_pdf.shutil, "which", return_value="/usr/bin/pdfinfo"), \
                mock.patch.object(extract_pdf, "run_utf8") as run:
            run.return_value = subprocess.CompletedProcess(["pdfinfo"], 1, "", "bad pdf")
            self.assertIsNone(extract_pdf.pdf_page_count(Path("book.pdf")))


class OcrBackendTests(unittest.TestCase):
    """OCR 失败必须报错，不能把空串当正文并登记 backend=ocr。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = self.root / "book.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")
        self.work = self.root / "_ocr_pages"

    def _extract(self, *, langs="chi_sim\neng\nosd", ppm_rc=0, tess_rc=0, tess_out="正文",
                 tess_err="", images=("page-1.png",)):
        def fake_run(command, **kwargs):
            tool = Path(command[0]).name
            if "--list-langs" in command:
                return subprocess.CompletedProcess(command, 0, f"List of available languages ({len(langs.splitlines())}):\n{langs}\n", "")
            if tool == "pdftoppm":
                if ppm_rc == 0:
                    self.work.mkdir(parents=True, exist_ok=True)
                    for name in images:
                        (self.work / name).write_bytes(b"png")
                return subprocess.CompletedProcess(command, ppm_rc, "", "render boom" if ppm_rc else "")
            if tool == "tesseract":
                return subprocess.CompletedProcess(command, tess_rc, tess_out if tess_rc == 0 else "", tess_err)
            raise AssertionError(f"unexpected command: {command}")

        with mock.patch.object(extract_pdf.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
                mock.patch.object(extract_pdf, "run_utf8", side_effect=fake_run):
            return extract_pdf.extract_ocr(self.pdf, 1, 1, 200, "chi_sim+eng", None, self.work)

    def test_success_returns_page_text(self):
        self.assertEqual(self._extract(), ["正文"])

    def test_missing_language_pack_is_actionable(self):
        with self.assertRaises(SystemExit) as caught:
            self._extract(langs="eng\nosd")
        message = str(caught.exception)
        self.assertIn("chi_sim", message)
        self.assertIn("语言包", message)
        self.assertIn("--tessdata-dir", message)

    def test_tesseract_nonzero_exit_is_not_empty_body(self):
        with self.assertRaises(SystemExit) as caught:
            self._extract(tess_rc=1, tess_err="Error opening data file chi_sim.traineddata")
        message = str(caught.exception)
        self.assertIn("tesseract", message)
        self.assertIn("退出码 1", message)
        self.assertIn("语言包", message)

    def test_pdftoppm_failure_is_actionable(self):
        with self.assertRaises(SystemExit) as caught:
            self._extract(ppm_rc=1)
        self.assertIn("pdftoppm", str(caught.exception))
        self.assertIn("render boom", str(caught.exception))

    def test_no_rendered_image_is_failure(self):
        with self.assertRaises(SystemExit) as caught:
            self._extract(images=())
        self.assertIn("页图", str(caught.exception))

    def test_stale_own_images_are_removed_but_user_files_kept(self):
        self.work.mkdir(parents=True)
        (self.work / "page-99.png").write_bytes(b"stale")
        (self.work / "page-photo.png").write_bytes(b"user")
        (self.work / "notes.png").write_bytes(b"user")
        self.assertEqual(self._extract(), ["正文"])
        self.assertFalse((self.work / "page-99.png").exists())
        self.assertTrue((self.work / "page-photo.png").exists())
        self.assertTrue((self.work / "notes.png").exists())

    def test_clean_stale_only_matches_own_pattern(self):
        self.work.mkdir(parents=True)
        for name in ("page-1.png", "page-0002.png", "page-x.png", "page-1.png.bak", "other.png"):
            (self.work / name).write_bytes(b"x")
        self.assertEqual(extract_pdf.clean_stale_ocr_images(self.work), 2)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["other.png", "page-1.png.bak", "page-x.png"])


class DecideBeforeWriteTests(unittest.TestCase):
    """不可用的正文不落盘：先判定，再写文件。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = self.root / "book.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")
        self.output = self.root / "content.md"
        self.report = self.root / "extract.json"

    def _main(self, backend, pages_text):
        argv = [
            "extract_pdf.py", str(self.pdf),
            "--output", str(self.output), "--report", str(self.report),
            "--backend", backend,
        ]
        buffer = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(extract_pdf, "extract_text_layer", return_value=list(pages_text)), \
                mock.patch.object(extract_pdf, "extract_ocr", return_value=list(pages_text)), \
                mock.patch.object(extract_pdf, "pdf_page_count", return_value=len(pages_text)), \
                mock.patch.object(extract_pdf, "tool_version", return_value="test"), \
                contextlib.redirect_stdout(buffer):
            code = extract_pdf.main()
        return code, buffer.getvalue()

    def test_scanned_text_backend_writes_no_markdown(self):
        code, printed = self._main("text", ["", ""])
        self.assertEqual(code, 2)
        self.assertFalse(self.output.exists())
        self.assertIn("未写出正文", printed)
        payload = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertFalse(payload["usable"])
        self.assertTrue(payload["scan_detected"])

    def test_previous_output_is_not_claimed_as_this_run(self):
        self.output.write_text("旧结果\n", encoding="utf-8", newline="\n")
        code, printed = self._main("text", ["", ""])
        self.assertEqual(code, 2)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "旧结果\n")
        self.assertIn("此前运行", printed)

    def test_ocr_all_empty_is_not_registered_as_body(self):
        code, printed = self._main("ocr", ["", ""])
        self.assertEqual(code, 2)
        self.assertFalse(self.output.exists())
        self.assertIn("全空", printed)

    def test_usable_text_is_written_with_lf(self):
        code, _ = self._main("text", ["这是一页足够长的正文内容，用来通过扫描件判定阈值。" * 3])
        self.assertEqual(code, 0)
        body = self.output.read_bytes()
        self.assertNotIn(b"\r\n", body)
        self.assertIn("<!-- Page 1 -->".encode("utf-8"), body)
        payload = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertNotIn("usable", payload)


if __name__ == "__main__":
    unittest.main()
