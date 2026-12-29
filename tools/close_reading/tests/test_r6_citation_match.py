#!/usr/bin/env python3
"""R6 认识论补丁之二：引文 mismatch 判定（借 deep-read-summarize 的四态）。

现状：`verify_refs` 只回答"锚点在不在"（存在性），`verify_evidence` 回答"重叠分高不高"
（相关性）。中间缺一态：**锚点存在、但引文根本没落在这个锚点里**——这是"引错了地方"，
比"重叠分低"更确定，不该混在低分 review 里。

四态（与 deep-read-summarize 的 citationVerification 对齐）：

| 状态 | 含义 |
|---|---|
| `verified` | 引文逐字出现在锚点所指文本中（空白归一后） |
| `mismatch` | 锚点存在，但引文不在该锚点里——**引错地方** |
| `unverified` | 无法判定（锚点缺失、或 claim 不是逐字引用而是改写） |
| `not_applicable` | 该条目不是引文型主张（无 claim 文本可核） |

关键纪律：**只对"逐字引文"判 mismatch**。改写型 claim（综合归纳/解读）本来就不该
逐字命中，判 mismatch 会误伤——它们留在 `unverified`，交人工与重叠分处理。
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT))


CONTENT = """<!-- S001#C001 -->
<!-- pages: 3 -->
## 第一章
<!-- S001#C001-P0001 -->
<!-- pages: 3 -->
市场操纵与内幕叙事只能作为历史案例。

<!-- S001#C001-P0002 -->
<!-- pages: 3 -->
今天天气很好，适合散步。
"""


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class CitationMatchTests(unittest.TestCase):
    """核心判定函数：引文 vs 锚点文本。"""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib.blocks import load_paragraphs

        self.paragraphs, self.by_page = load_paragraphs(CONTENT)

    def _judge(self, claim, ref, statement_type="原文主张"):
        from lib.citation_match import judge_citation

        return judge_citation(
            claim=claim, ref=ref, statement_type=statement_type,
            paragraphs=self.paragraphs, by_page=self.by_page,
        )

    def test_verbatim_quote_is_verified(self):
        result = self._judge("市场操纵与内幕叙事只能作为历史案例。", "S001#C001-P0001")
        self.assertEqual(result["status"], "verified")

    def test_whitespace_normalized_quote_is_verified(self):
        """只归一空白，不做模糊匹配——这是纪律。"""
        result = self._judge("市场操纵与内幕叙事  只能作为历史案例", "S001#C001-P0001")
        self.assertEqual(result["status"], "verified")

    def test_quote_from_other_paragraph_is_mismatch(self):
        """引文真实存在，但不在这个锚点里 → mismatch（引错地方）。"""
        result = self._judge("今天天气很好，适合散步。", "S001#C001-P0001")
        self.assertEqual(result["status"], "mismatch")
        self.assertIn("S001#C001-P0001", result["detail"])

    def test_missing_anchor_is_unverified_not_mismatch(self):
        """锚点不存在是存在性问题（verify_refs 管），不是 mismatch。"""
        result = self._judge("市场操纵与内幕叙事只能作为历史案例。", "S001#C001-P0099")
        self.assertEqual(result["status"], "unverified")

    def test_rewritten_claim_is_unverified_not_mismatch(self):
        """综合归纳/解读不是逐字引文，判 mismatch 会误伤。"""
        result = self._judge(
            "作者认为市场操纵只能当作历史来看待，不能照搬到今天。",
            "S001#C001-P0001",
            statement_type="综合归纳",
        )
        self.assertEqual(result["status"], "unverified")

    def test_empty_claim_is_not_applicable(self):
        result = self._judge("", "S001#C001-P0001")
        self.assertEqual(result["status"], "not_applicable")

    def test_page_ref_is_checked_against_page_text(self):
        """页锚点：引文要出现在该页的正文里。"""
        result = self._judge("市场操纵与内幕叙事只能作为历史案例。", "S001#p.3")
        self.assertEqual(result["status"], "verified")
        result = self._judge("完全不存在的一句话。", "S001#p.3")
        self.assertEqual(result["status"], "mismatch")

    def test_quoted_fragment_inside_longer_claim_is_verified(self):
        """claim 里含引号包住的逐字片段时，片段命中即 verified。"""
        result = self._judge(
            '作者说“市场操纵与内幕叙事只能作为历史案例”，因此不能照搬。',
            "S001#C001-P0001",
        )
        self.assertEqual(result["status"], "verified")


class VerifyRefsReportTests(unittest.TestCase):
    """报告层：四态计数进 reference-integrity.json，mismatch 可被门禁取用。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name)
        extract = self.results / "extracted" / "src"
        write_json(extract / "manifest.json", {"source_id": "S001"})
        (extract / "content.md").write_text(CONTENT, encoding="utf-8")
        self.quality = self.results / "quality"
        self.quality.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.temp.cleanup()

    def _asset(self, claim, ref, statement_type="原文主张"):
        return {
            "schema_version": "1.3",
            "mode": "single",
            "metadata": {"source_ids": ["S001"], "title": "t", "text_type": "book",
                         "extraction_status": "unknown", "missing_information": []},
            "core_arguments": [{
                "argument_id": "S001-A01",
                "argument": claim,
                "statement_type": statement_type,
                "evidence": [{"claim": claim, "source_refs": [ref]}],
                "source_refs": [ref],
                "confidence": "中",
            }],
            "theme_tree": [{"theme": "t", "argument_ids": ["S001-A01"]}],
        }

    def _run(self, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "core" / "verify_refs.py"),
             "--results-dir", str(self.results),
             "--output", str(self.quality / "reference-integrity.json"), *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=CHILD_ENV,
        )

    def _report(self):
        return json.loads((self.quality / "reference-integrity.json").read_text(encoding="utf-8"))

    def test_verbatim_asset_reports_verified(self):
        write_json(self.results / "single" / "a.json",
                   self._asset("市场操纵与内幕叙事只能作为历史案例。", "S001#C001-P0001"))
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = self._report()["summary"]
        self.assertEqual(summary["mismatch_refs"], 0)
        self.assertGreater(summary["verified_refs"], 0)

    def test_wrong_paragraph_reports_mismatch(self):
        write_json(self.results / "single" / "a.json",
                   self._asset("今天天气很好，适合散步。", "S001#C001-P0001"))
        proc = self._run()
        # mismatch 不改变退出码（它是诊断，不是阻断）——阻断由 --max-mismatch 决定
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        summary = self._report()["summary"]
        self.assertGreater(summary["mismatch_refs"], 0)

    def test_max_mismatch_gate_fails(self):
        write_json(self.results / "single" / "a.json",
                   self._asset("今天天气很好，适合散步。", "S001#C001-P0001"))
        proc = self._run("--max-mismatch", "0")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("mismatch", proc.stdout)


if __name__ == "__main__":
    unittest.main()
