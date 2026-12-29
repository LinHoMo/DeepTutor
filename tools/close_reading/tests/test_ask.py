"""ask.py（段落级检索）的测试。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))

from export import ask  # noqa: E402

CONTENT = """<!-- S001#C001 -->
<!-- pages: 1 -->
# 第一章

<!-- S001#C001-P0001 -->
<!-- Page 1 -->
杠杆会放大亏损，普通人应当远离杠杆。

<!-- S001#C001-P0002 -->
<!-- Page 2 -->
止损要在建仓前写清楚，触发即执行，不事后移动条件。
"""

SINGLE = {
    "schema_version": "1.3",
    "mode": "single",
    "core_arguments": [
        {
            "argument_id": "S001-A01",
            "statement_type": "综合归纳",
            "argument": "杠杆放大亏损，普通人应当远离杠杆。",
            "source_refs": ["S001#C001-P0001"],
            "evidence": [{"claim": "原文指出杠杆放大亏损", "source_refs": ["S001#C001-P0001"]}],
            "counter_evidence": [{"claim": "原文未列出反例", "source_refs": []}],
            "boundary": ["仅限原文讨论的普通投资者场景"],
        }
    ],
}


class AskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = Path(self.tmp.name)
        extracted = self.results / "extracted" / "demo"
        extracted.mkdir(parents=True)
        (extracted / "manifest.json").write_text('{"source_id": "S001"}', encoding="utf-8")
        (extracted / "content.md").write_text(CONTENT, encoding="utf-8")
        (extracted / "parents.jsonl").write_text(
            '{"source_id": "S001", "chapter_id": "C001", "chapter_title": "第一章", '
            '"section_path_text": "第一章 > 风险"}\n',
            encoding="utf-8",
        )
        single_dir = self.results / "single"
        single_dir.mkdir(parents=True, exist_ok=True)
        (single_dir / "demo.json").write_text(
            json.dumps(SINGLE, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.db = self.results / "quality" / "ask-index.sqlite"

    def test_index_and_query_by_anchor(self):
        stats = ask.build(self.results, self.db)
        self.assertEqual(stats["paragraphs"], 2)
        result = ask.search(self.results, "建仓前写清楚", self.db, top=2)
        self.assertEqual(result["results"][0]["ref"], "S001#C001-P0002")
        self.assertEqual(result["results"][0]["page"], 2)
        self.assertIn("风险", result["results"][0]["section_path"])

    def test_short_chinese_query_falls_back(self):
        ask.build(self.results, self.db)
        result = ask.search(self.results, "杠杆", self.db, top=2)
        self.assertTrue(result["results"])
        self.assertEqual(result["results"][0]["ref"], "S001#C001-P0001")

    def test_source_filter(self):
        ask.build(self.results, self.db)
        result = ask.search(self.results, "止损", self.db, top=3, source="S002")
        self.assertEqual(result["results"], [])

    def test_default_output_unchanged_by_argument_flag(self):
        ask.build(self.results, self.db)
        result = ask.search(self.results, "杠杆", self.db, top=2)
        self.assertEqual(set(result), {"query", "results", "note"})
        self.assertEqual(
            result["note"],
            "只返回原文段落与锚点，不生成结论；需要解释时把 ref 交给能力卡或模型，并保留锚点。",
        )
        first = result["results"][0]
        self.assertEqual(set(first), {"ref", "source_id", "page", "section_path", "snippet"})
        self.assertNotIn("arguments", first)

    def test_with_arguments_attaches_verbatim_cards(self):
        ask.build(self.results, self.db)
        result = ask.search(self.results, "杠杆", self.db, top=2, with_arguments=True)
        cards = result["results"][0]["arguments"]
        self.assertEqual(len(cards), 1)
        card = cards[0]
        expected = SINGLE["core_arguments"][0]
        for key in ("argument_id", "statement_type", "argument", "source_refs", "counter_evidence", "boundary"):
            self.assertEqual(card[key], expected[key])
        raw = (self.results / "single" / "demo.json").read_text(encoding="utf-8")
        self.assertIn(card["argument"], raw)
        self.assertIn(card["boundary"][0], raw)

    def test_no_associated_argument_returns_empty_list(self):
        ask.build(self.results, self.db)
        result = ask.search(self.results, "建仓前写清楚", self.db, top=2, with_arguments=True)
        self.assertEqual(result["results"][0]["ref"], "S001#C001-P0002")
        self.assertEqual(result["results"][0]["arguments"], [])

    def test_evidence_source_refs_also_match(self):
        payload = {
            "core_arguments": [
                {
                    "argument_id": "S001-A02",
                    "statement_type": "原文主张",
                    "argument": "止损条件应在建仓前写清楚。",
                    "source_refs": [],
                    "evidence": [{"claim": "原文要求建仓前写清楚止损", "source_refs": ["S001#C001-P0002"]}],
                }
            ]
        }
        (self.results / "single" / "demo.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        ask.build(self.results, self.db)
        result = ask.search(self.results, "建仓前写清楚", self.db, top=2, with_arguments=True)
        cards = result["results"][0]["arguments"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["argument_id"], "S001-A02")
        self.assertNotIn("counter_evidence", cards[0])
        self.assertNotIn("boundary", cards[0])


if __name__ == "__main__":
    unittest.main()
