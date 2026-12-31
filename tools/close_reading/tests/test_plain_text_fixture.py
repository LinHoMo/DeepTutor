#!/usr/bin/env python3

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from core.prepare_book import prepare_book  # noqa: E402


class PlainTextFixtureTests(unittest.TestCase):
    def test_headed_book_builds_chapters_and_text_provenance(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "headed"
            result = prepare_book(ROOT / "tests/fixtures/plain-text/book.md", out, "S900", title="纯文本样本")
            self.assertEqual(result["statistics"]["chapter_count"], 4)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["source_kind"], "input_file")
            self.assertEqual(manifest["extraction"]["backend"], "text")

    def test_unheaded_book_is_one_chapter_and_disclosed(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "unheaded"
            result = prepare_book(ROOT / "tests/fixtures/plain-text/unheaded.md", out, "S901", title="无标题文本")
            self.assertEqual(result["statistics"]["chapter_count"], 1)
            self.assertEqual(result["statistics"]["parent_chunk_count"], 1)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(any("未发现标题层级" in warning for warning in manifest["warnings"]))


if __name__ == "__main__":
    unittest.main()
