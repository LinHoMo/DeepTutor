#!/usr/bin/env python3

import os
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"
sys.path.insert(0, str(SCRIPTS))

from lib.briefs import validate_brief  # noqa: E402
from core.prepare_book import prepare_book  # noqa: E402

BRIEF_PATH = ROOT / "tests" / "fixtures" / "plain-text" / "chapter-brief.json"
BOOK_PATH = ROOT / "tests" / "fixtures" / "plain-text" / "book.md"


class ChapterBriefTests(unittest.TestCase):
    def setUp(self):
        self.brief = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))

    def test_valid_brief_passes(self):
        self.assertEqual(validate_brief(copy.deepcopy(self.brief)), [])

    def test_complete_status_requires_full_coverage(self):
        brief = copy.deepcopy(self.brief)
        brief["coverage"]["paragraphs_covered"] = 1
        brief["coverage"]["complete"] = False
        errors = validate_brief(brief)
        self.assertTrue(any("status=complete" in error for error in errors), errors)

    def test_theme_must_reference_known_claim(self):
        brief = copy.deepcopy(self.brief)
        brief["themes"][0]["claim_ids"].append("S900-A99")
        errors = validate_brief(brief)
        self.assertTrue(any("unknown claim" in error for error in errors), errors)

    def test_claim_requires_source_refs(self):
        brief = copy.deepcopy(self.brief)
        brief["claims"][0]["source_refs"] = []
        errors = validate_brief(brief)
        self.assertTrue(any("source_refs must not be empty" in error for error in errors), errors)

    def test_cli_checks_refs_and_paragraph_count(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            results = root / "results"
            prepare_book(BOOK_PATH, results / "extracted" / "text-headed", "S900", title="纯文本样本")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "core" / "validate_output.py"),
                    "--brief",
                    str(BRIEF_PATH),
                    "--results-dir",
                    str(results),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("Valid chapter brief", proc.stdout)


if __name__ == "__main__":
    unittest.main()
