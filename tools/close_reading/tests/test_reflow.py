"""Tests for OCR line reflow and the anomaly scanner."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "funnelread" / "toolchain" / "ingest" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reflow_mod = load("reflow_wrapped_text")
anomaly_mod = load("audit_ocr_anomalies")


class ReflowTests(unittest.TestCase):
    def test_joins_wrapped_lines_inside_block(self):
        source = "投资要有耐心，不要\n追高也不能恐慌，\n这是基本纪律。\n"
        result, stats = reflow_mod.reflow(source)
        self.assertEqual(result.strip(), "投资要有耐心，不要追高也不能恐慌，这是基本纪律。")
        self.assertEqual(stats["joined"], 2)

    def test_does_not_merge_across_blank_line(self):
        source = "第一段结束。\n\n第二段开始。\n"
        result, _ = reflow_mod.reflow(source)
        self.assertEqual([line for line in result.split("\n") if line], ["第一段结束。", "第二段开始。"])

    def test_preserves_headings_and_page_markers(self):
        source = "<!-- Page 12 -->\n## 标题\n正文第一行，\n正文第二行。\n"
        result, _ = reflow_mod.reflow(source)
        lines = [line for line in result.split("\n") if line]
        self.assertEqual(lines[0], "<!-- Page 12 -->")
        self.assertEqual(lines[1], "## 标题")
        self.assertEqual(lines[2], "正文第一行，正文第二行。")

    def test_paragraph_count_is_preserved(self):
        source = "一\n二\n\n三\n\n\n# 标题\n四\n五\n"
        before = reflow_mod._report(source)["paragraphs"]
        after_text, _ = reflow_mod.reflow(source)
        self.assertEqual(reflow_mod._report(after_text)["paragraphs"], before)


class AnomalyTests(unittest.TestCase):
    def test_flags_stray_symbol(self):
        self.assertIn("stray_symbol", anomaly_mod.scan_paragraph("可惜往往不一定正确 °"))

    def test_flags_glued_particle(self):
        self.assertIn("glued_particle", anomaly_mod.scan_paragraph("政策的影响和了市场"))

    def test_ignores_clean_sentence(self):
        self.assertEqual(anomaly_mod.scan_paragraph("市场泡沫已经充分被释放。"), [])

    def test_paragraph_split_keeps_refs(self):
        content = (
            "<!-- S001#C001-P0001 -->\n"
            "第一行，\n第二行。\n\n"
            "<!-- S001#C001-P0002 -->\n第三段。\n"
        )
        items = anomaly_mod.paragraphs(content)
        self.assertEqual([item["ref"] for item in items], ["S001#C001-P0001", "S001#C001-P0002"])


if __name__ == "__main__":
    unittest.main()
