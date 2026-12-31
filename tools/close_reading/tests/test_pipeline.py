"""pipeline.py（阶段 DAG）的测试：窗口、跳过、断点、陈旧检测。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # 子进程输出统一 UTF-8，父进程按 UTF-8 解码

sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from export import pipeline  # noqa: E402

SAMPLE = """<!-- S999#C001 -->
<!-- pages: 1 -->
# 第一章 测试

<!-- S999#C001-P0001 -->
这是第一段，用来验证阶段编排能否把 Markdown 变成父子块与质量报告。

<!-- Page 2 -->
<!-- S999#C002 -->
## 第二章 测试

<!-- S999#C002-P0001 -->
第二段文字，用来验证章节、页码与引用标记的继承关系。
"""


def run_pipeline(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "funnelread" / "toolchain" / "export" / "pipeline.py"), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=CHILD_ENV,
    )


class PlanTest(unittest.TestCase):
    def test_stage_window_is_contiguous(self):
        stages = [pipeline.Stage(name, [], [], []) for name in pipeline.STAGE_ORDER]
        selected = pipeline.select(stages, "clean", "chunk")
        self.assertEqual([s.name for s in selected], ["clean", "reflow", "chunk"])

    def test_unknown_window_falls_back_to_edges(self):
        stages = [pipeline.Stage(name, [], [], []) for name in pipeline.STAGE_ORDER]
        self.assertEqual([s.name for s in pipeline.select(stages, None, "verify")][-1], "verify")
        self.assertEqual(pipeline.select(stages, "verify", None)[0].name, "verify")


class PipelineIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = Path(self.tmp.name)
        self.book = self.results / "extracted" / "demo"
        self.book.mkdir(parents=True)
        (self.results / "quality").mkdir()
        (self.book / "content.structured.md").write_text(SAMPLE, encoding="utf-8", newline="\n")
        self.args = [
            "--book-dir", str(self.book),
            "--results-dir", str(self.results),
            "--source-id", "S999",
            "--title", "测试书",
            "--from", "chunk",
            "--to", "verify",
        ]

    def test_chunk_to_verify_then_status(self):
        result = run_pipeline("run", *self.args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.book / "parents.jsonl").is_file())
        self.assertTrue((self.results / "quality" / "reference-integrity.json").is_file())

        status = run_pipeline("status", "--book-dir", str(self.book), "--results-dir", str(self.results))
        payload = json.loads(status.stdout)
        stages = {row["stage"]: row["status"] for row in payload["stages"]}
        self.assertEqual(stages["chunk"], "fresh")

        parents = self.book / "parents.jsonl"
        parents.write_text(parents.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        status = run_pipeline("status", "--book-dir", str(self.book), "--results-dir", str(self.results))
        stages = {row["stage"]: row["status"] for row in json.loads(status.stdout)["stages"]}
        self.assertEqual(stages["chunk"], "stale")

    def test_destructive_stage_skips_without_force(self):
        first = run_pipeline("run", *self.args)
        self.assertEqual(first.returncode, 0)
        second = run_pipeline("run", *self.args, "--resume")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("skip chunk", second.stdout)

    def test_dry_run_writes_no_manifest(self):
        result = run_pipeline("run", *self.args, "--dry-run")
        self.assertEqual(result.returncode, 0)
        self.assertFalse((self.book / "runs" / "latest.json").exists())
        self.assertIn("[dry-run] chunk", result.stdout)


FIXTURE_PDF = ROOT / "tests" / "fixtures" / "out" / "text_pdf" / "text_pdf.pdf"


def has_pdftotext() -> bool:
    import shutil

    return shutil.which("pdftotext") is not None


@unittest.skipUnless(FIXTURE_PDF.is_file() and has_pdftotext(), "缺少夹具 PDF 或 pdftotext")
class PdfChainTest(unittest.TestCase):
    """从 PDF 文件开始跑 extract → reflow → chunk → verify（不含 report，避免递归跑单测）。"""

    def test_pdf_to_parents_and_manifest_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp)
            book = results / "extracted" / "demo"
            book.mkdir(parents=True)
            (results / "quality").mkdir()
            result = run_pipeline(
                "run",
                "--book-dir", str(book),
                "--results-dir", str(results),
                "--source-id", "S999",
                "--title", "夹具 PDF",
                "--pdf", str(FIXTURE_PDF),
                "--backend", "text",
                "--reflow", "--reflow-input", "content.raw.md",
                "--origin", str(FIXTURE_PDF),
                "--source-path", "sources/S999.pdf",
                "--source-pages", "1",
                "--from", "extract", "--to", "verify",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((book / "content.raw.md").is_file())
            self.assertTrue((book / "parents.jsonl").is_file())
            manifest = json.loads((book / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest.get("extraction") or {}).get("backend"), "text")


if __name__ == "__main__":
    unittest.main()
