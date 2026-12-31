#!/usr/bin/env python3
"""0.11.0 质量门禁/修订工作流的回归测试。

这些测试不依赖 `project/` 数据；每个用例在临时目录里造最小资产、manifest、
parents 和 content，避免"测试只对真实书有效"。
"""

import os
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "funnelread" / "toolchain"


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest().upper()


def minimal_asset(arguments, theme=None, source_refs=None):
    return {
        "schema_version": "1.2",
        "mode": "single",
        "metadata": {
            "source_ids": ["S001"],
            "reading_coverage": {"complete": True, "covered_chunks": 3, "total_chunks": 3},
            "coverage_mode": "thematic",
        },
        "core_arguments": arguments,
        "theme_tree": theme
        or [{"theme": "测试主题", "argument_ids": [arg["argument_id"] for arg in arguments]}],
        "key_concepts": [],
        "action_guide": [],
        "limitations": [],
    }


def argument(argument_id, text, refs, confidence="中", evidence_refs=None):
    evidence = evidence_refs if evidence_refs is not None else refs
    return {
        "argument_id": argument_id,
        "argument": text,
        "evidence": [{"claim": text, "source_refs": list(evidence)}],
        "source_refs": list(refs),
        "confidence": confidence,
        "confidence_basis": "测试依据",
        "evidence_type": "案例",
        "section_path": ["第1章"],
    }


class AssetMetricsTests(unittest.TestCase):
    def test_semantic_coverage_uses_text_chapters_not_loaded_chunks(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            extract = results / "extracted" / "src"
            write_json(extract / "manifest.json", {"source_id": "S001"})
            write_jsonl(
                extract / "parents.jsonl",
                [
                    {"chapter_id": "C001", "text": "正文一", "source_refs": ["S001#C001-P0001"]},
                    {"chapter_id": "C002", "text": "", "source_refs": ["S001#C002-P0001"]},
                    {"chapter_id": "C003", "text": "正文三", "source_refs": ["S001#C003-P0001"]},
                ],
            )
            asset = minimal_asset([argument("S001-A01", "论点", ["S001#C001-P0001"])])
            write_json(results / "single" / "a.json", asset)

            sys.path.insert(0, str(SCRIPTS))
            from lib.asset_metrics import build_metrics

            metrics = build_metrics(asset, results)
            coverage = metrics["semantic_coverage"]
            self.assertEqual(coverage["chapters_with_text"], 2)
            self.assertEqual(coverage["chapters_cited"], 1)
            self.assertEqual(coverage["cited_ratio"], 0.5)
            self.assertEqual(coverage["uncited_chapters"], ["C003"])

    def test_ref_union_checks_evidence_not_top(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib.asset_metrics import build_metrics

        asset = minimal_asset(
            [argument("S001-A01", "论点", ["S001#C001-P0001"], evidence_refs=["S001#C001-P0001", "S001#C002-P0001"])]
        )
        metrics = build_metrics(asset, None)
        self.assertFalse(metrics["ref_union"]["pass"])
        self.assertEqual(metrics["ref_union"]["missing_from_top"], ["S001#C002-P0001"])

    def test_budget_exception_is_explicit(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib.asset_metrics import build_metrics

        asset = minimal_asset([argument("S001-A01", "论点", ["S001#C001-P0001"])])
        asset["metadata"]["argument_budget_exception"] = {"approved_limit": 18, "reason": "长篇书"}
        metrics = build_metrics(asset, None)
        self.assertEqual(metrics["metrics"]["argument_budget_approved_limit"], 18)
        self.assertTrue(metrics["metrics"]["argument_budget_ok"])


class AssetQualityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name) / "results"
        self.extract = self.results / "extracted" / "src"
        write_json(self.extract / "manifest.json", {"source_id": "S001"})
        write_jsonl(
            self.extract / "parents.jsonl",
            [
                {"chapter_id": "C001", "text": "原文只讲风险匹配。", "source_refs": ["S001#C001-P0001"]},
                {"chapter_id": "C002", "text": "原文讲止损。", "source_refs": ["S001#C002-P0001"]},
                {"chapter_id": "C003", "text": "未引用正文。", "source_refs": ["S001#C003-P0001"]},
            ],
        )
        (self.extract / "content.md").write_text(
            "<!-- S001#C001-P0001 -->\n原文只讲风险匹配。\n\n<!-- S001#C002-P0001 -->\n原文讲止损。\n\n<!-- S001#C003-P0001 -->\n未引用正文。\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_ref_union_and_overconfidence_are_critical(self):
        asset = minimal_asset(
            [
                argument("S001-A01", "论点", ["S001#C001-P0001"], evidence_refs=["S001#C001-P0001", "S001#C002-P0001"]),
                argument("S001-A02", "风险匹配必须量力而行。", ["S001#C001-P0001"], confidence="高"),
            ]
        )
        write_json(self.results / "single" / "a.json", asset)
        output = self.results / "quality" / "asset-quality.json"
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "core" / "check_asset_quality.py"), "--results-dir", str(self.results), "--output", str(output)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        report = json.loads(output.read_text(encoding="utf-8"))
        # finalize_release 靠 file 字段找回资产；section_path 校验曾把函数参数 path 覆盖成章节名。
        self.assertEqual(Path(report["assets"][0]["file"]).resolve(), (self.results / "single" / "a.json").resolve())
        self.assertEqual(report["summary"]["critical"], 2)
        kinds = {issue["kind"] for asset in report["assets"] for issue in asset["issues"]}
        self.assertIn("ref_union", kinds)
        self.assertIn("confidence_overgraded", kinds)
        self.assertIn("claim_scope", kinds)


class ReportConsistencyTests(unittest.TestCase):
    def make_markdown(self, count: int) -> str:
        arguments = "\n\n".join(
            f"{index}. **论点{index}** 测试。（`S001#C001-P0001`）" for index in range(1, count + 1)
        )
        return f"""# 测试

## 第 2 层

### 核心论点

{arguments}

### 关键概念

| 概念 | 定义 | 来源 |
|---|---|---|
| 测试概念 | 定义 | `S001#C001-P0001` |

## 第 3 层

### 人类落地指南

1. **行动**：做一件事。（`S001#C001-P0001`）

## 第 4 层

### 局限、争议与风险

1. **局限**：测试。（模型观察）
"""

    def test_counts_match(self):
        sys.path.insert(0, str(SCRIPTS))
        import render_report  # noqa: E402

        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            asset = minimal_asset([argument("S001-A01", "论点", ["S001#C001-P0001"])])
            asset["metadata"]["title"] = "测试"
            asset["metadata"]["asset_version"] = "v1"
            asset["key_concepts"] = [{"term": "测试概念", "definition": "定义", "source_refs": ["S001#C001-P0001"]}]
            asset["action_guide"] = [{"step": 1, "action": "行动", "basis": "原文方法", "source_refs": ["S001#C001-P0001"]}]
            asset["limitations"] = [{"issue": "局限", "type": "局限", "source_refs": []}]
            asset_path = results / "single" / "a.json"
            write_json(asset_path, asset)
            asset_path.with_suffix(".md").write_text(render_report.render(asset, asset_path), encoding="utf-8")
            output = results / "quality" / "report-consistency.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "core" / "check_report_consistency.py"), "--results-dir", str(results), "--output", str(output)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["count_mismatch"], 0)

    def test_legacy_markdown_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            asset = minimal_asset(
                [
                    argument("S001-A01", "论点1", ["S001#C001-P0001"]),
                    argument("S001-A02", "论点2", ["S001#C001-P0001"]),
                ]
            )
            write_json(results / "single" / "a.json", asset)
            (results / "single" / "a.md").write_text(self.make_markdown(1), encoding="utf-8")
            output = results / "quality" / "report-consistency.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "core" / "check_report_consistency.py"), "--results-dir", str(results), "--output", str(output)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["projection_mismatch"], 1)
            self.assertEqual(report["summary"]["legacy_assets"], 1)


class CompareAssetsTests(unittest.TestCase):
    def test_evidence_union_regression_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            old = minimal_asset(
                [argument("S001-A01", "旧论点", ["S001#C001-P0001"], evidence_refs=["S001#C001-P0001", "S001#C002-P0001"])]
            )
            new = minimal_asset([argument("S001-A01", "新论点", ["S001#C001-P0001"])])
            write_json(results / "old.json", old)
            write_json(results / "new.json", new)
            output = results / "compare.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "core" / "compare_assets.py"),
                    "--old",
                    str(results / "old.json"),
                    "--new",
                    str(results / "new.json"),
                    "--results-dir",
                    str(results),
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["verdict"], "regressed")
            self.assertIn("evidence_union_refs", {item["metric"] for item in report["regressions"]})


class ReviseAssetTests(unittest.TestCase):
    def test_patch_normalizes_refs_and_writes_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            base = minimal_asset(
                [argument("S001-A01", "旧论点", ["S001#C001-P0001"], evidence_refs=["S001#C001-P0001", "S001#C002-P0001"])]
            )
            write_json(root / "base.json", base)
            patch = {
                "patch_id": "S001-v2",
                "asset_version": "v2",
                "supersedes": "v1",
                "append_arguments": [argument("S001-A02", "新论点", ["S001#C003-P0001"])],
                "update_arguments": [{"argument_id": "S001-A01", "set": {"confidence": "高"}}],
                "update_themes": [{"theme": "测试主题", "set": {"argument_ids": ["S001-A01", "S001-A02"]}}],
            }
            write_json(root / "patch.json", patch)
            write_jsonl(
                root / "parents.jsonl",
                [
                    {"source_refs": ["S001#C001-P0001"]},
                    {"source_refs": ["S001#C002-P0001"]},
                    {"source_refs": ["S001#C003-P0001"]},
                ],
            )
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "export" / "revise_asset.py"),
                    "--base",
                    str(root / "base.json"),
                    "--patch",
                    str(root / "patch.json"),
                    "--parents",
                    str(root / "parents.jsonl"),
                    "--allow-chapters",
                    "C001,C002,C003",
                    "--out-dir",
                    str(out),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            revised = json.loads((out / "asset.json").read_text(encoding="utf-8"))
            first = revised["core_arguments"][0]
            self.assertEqual(first["source_refs"], ["S001#C001-P0001", "S001#C002-P0001"])
            self.assertEqual(first["confidence"], "高")
            self.assertEqual(len(revised["core_arguments"]), 2)
            revision = json.loads((out / "revision.json").read_text(encoding="utf-8"))
            self.assertEqual(revision["normalized_refs"][0]["argument_id"], "S001-A01")
            self.assertTrue((out / "diff.md").is_file())

    def test_disallowed_chapter_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_json(root / "base.json", minimal_asset([argument("S001-A01", "旧", ["S001#C001-P0001"])]))
            write_json(
                root / "patch.json",
                {"append_arguments": [argument("S001-A02", "越界", ["S001#C004-P0001"])]},
            )
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "export" / "revise_asset.py"),
                    "--base",
                    str(root / "base.json"),
                    "--patch",
                    str(root / "patch.json"),
                    "--allow-chapters",
                    "C001",
                    "--out-dir",
                    str(root / "out"),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)


class BestPointerTests(unittest.TestCase):
    def test_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            delivery = results / "single" / "a.json"
            write_json(delivery, {"ok": True})
            best = {
                "books": {
                    "S001": {
                        "best_version": "v2",
                        "sha256": {"json": "0" * 64},
                        "delivery": {"json": str(delivery)},
                    }
                }
            }
            write_json(results / "reanalysis" / "best.json", best)
            output = results / "quality" / "best-pointer.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "core" / "check_best_pointer.py"), "--results-dir", str(results), "--output", str(output)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["failed"], 1)

    def test_matching_hash_passes(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp)
            delivery = results / "single" / "a.json"
            write_json(delivery, {"ok": True})
            best = {
                "books": {
                    "S001": {
                        "best_version": "v2",
                        "sha256": {"json": sha256(delivery)},
                        "delivery": {"json": str(delivery)},
                    }
                }
            }
            write_json(results / "reanalysis" / "best.json", best)
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "core" / "check_best_pointer.py"), "--results-dir", str(results)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


sys.path.insert(0, str(SCRIPTS))
from core.check_asset_quality import near_duplicate  # noqa: E402
from lib.asset_metrics import ref_chapter_key  # noqa: E402


class MultiChapterNamespaceTest(unittest.TestCase):
    """multi 的章节统计必须带来源前缀，否则两本书的 C013 会合并。"""

    def test_same_chapter_number_in_two_books_is_distinct(self):
        self.assertEqual(ref_chapter_key("S001#C013-P0046"), "S001#C013")
        self.assertEqual(ref_chapter_key("S002#C013-P0001"), "S002#C013")
        self.assertNotEqual(ref_chapter_key("S001#C013-P0046"), ref_chapter_key("S002#C013-P0001"))


class SectionPathDuplicateTest(unittest.TestCase):
    """section_path 不能把同一条标题写成上下两层。"""

    def test_ocr_correction_is_duplicate(self):
        self.assertTrue(near_duplicate("规律二: 万一做错了，一定要第一时间认镑", "规律二：万一做错了，一定要第一时间认错"))
        self.assertTrue(near_duplicate("股债配置比例纠偶或已开始", "股债配置比例纠偏或已开始"))

    def test_numbering_prefix_is_duplicate(self):
        self.assertTrue(near_duplicate("1. 大机构——小机构", "大机构——小机构"))
        self.assertTrue(near_duplicate("——3000 点需要坚持", "3000 点需要坚持"))

    def test_distinct_ordinals_are_not_duplicates(self):
        self.assertFalse(near_duplicate("规律二: 做股票的长期持有者", "规律三: 做股票要认错止损"))


def run_core(script: str, *args: str) -> subprocess.CompletedProcess:
    """统一编码契约：子进程 UTF-8 输出必须按 UTF-8 解码，避免 GBK 假失败。"""
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "core" / script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


class EnrichEvidenceRefsGuardTests(unittest.TestCase):
    """P0-2：补引用不得成为绕过证据门禁的后门。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name) / "results"
        extract = self.results / "extracted" / "src"
        write_json(extract / "manifest.json", {"source_id": "S001"})
        (extract / "content.md").write_text(
            "<!-- S001#C001 -->\n# 第一章\n"
            "<!-- S001#C001-P0001 -->\n今天天气很好，适合散步。\n"
            "<!-- S001#C001-P0002 -->\n养老金入市会带来长期资金增量。\n",
            encoding="utf-8",
            newline="\n",
        )
        self.asset = self.results / "single" / "a.json"
        write_json(self.asset, minimal_asset([argument("S001-A01", "养老金入市带来长期资金", ["S001#C001-P0001"])]))
        self.before = self.asset.read_bytes()

    def tearDown(self):
        self.temp.cleanup()

    def test_default_is_dry_run_with_diff(self):
        out = self.results / "quality" / "enrich-refs.json"
        proc = run_core(
            "enrich_evidence_refs.py", "--results-dir", str(self.results), "--output", str(out)
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("dry-run", proc.stdout)
        self.assertEqual(self.asset.read_bytes(), self.before)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(report["summary"]["items"], 1)
        self.assertEqual(report["files"][0]["changes"][0]["additions"], ["S001#C001-P0002"])

    def test_threshold_below_gate_is_rejected(self):
        proc = run_core(
            "enrich_evidence_refs.py", "--results-dir", str(self.results), "--threshold", "0.10", "--apply"
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("门禁", proc.stderr)
        self.assertEqual(self.asset.read_bytes(), self.before)

    def test_apply_backs_up_and_extends_refs(self):
        proc = run_core("enrich_evidence_refs.py", "--results-dir", str(self.results), "--apply")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        backup = self.results / "single" / "a.json.bak"
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.read_bytes(), self.before)
        data = json.loads(self.asset.read_text(encoding="utf-8"))
        self.assertEqual(
            data["core_arguments"][0]["evidence"][0]["source_refs"],
            ["S001#C001-P0001", "S001#C001-P0002"],
        )

    def test_gate_threshold_is_shared_constant(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib.asset_metrics import EVIDENCE_LOW_OVERLAP_THRESHOLD

        proc = run_core("enrich_evidence_refs.py", "--results-dir", str(self.results), "--output", str(self.results / "q.json"))
        report = json.loads((self.results / "q.json").read_text(encoding="utf-8"))
        self.assertEqual(report["threshold"], EVIDENCE_LOW_OVERLAP_THRESHOLD)
        self.assertEqual(report["gate_threshold"], EVIDENCE_LOW_OVERLAP_THRESHOLD)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class EnrichSectionPathGuardTests(unittest.TestCase):
    """P0-2：补 section_path 同样默认 dry-run，--apply 才写且留备份。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name) / "results"
        self.extract = self.results / "extracted" / "src"
        write_json(self.extract / "manifest.json", {"source_id": "S001"})
        (self.extract / "content.md").write_text(
            "<!-- S001#C001 -->\n# 第一章 标题\n<!-- S001#C001-P0001 -->\n正文。\n",
            encoding="utf-8",
            newline="\n",
        )
        self.parents = self.extract / "parents.jsonl"
        write_jsonl(self.parents, [{"chunk_id": "S001-PA001", "chapter_id": "C001", "text": "正文。"}])
        self.before = self.parents.read_bytes()

    def tearDown(self):
        self.temp.cleanup()

    def test_default_is_dry_run(self):
        proc = run_core("enrich_section_path.py", "--results-dir", str(self.results))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("dry-run", proc.stdout)
        self.assertEqual(self.parents.read_bytes(), self.before)
        self.assertFalse((self.extract / "_backup").exists())

    def test_apply_writes_with_backup(self):
        proc = run_core("enrich_section_path.py", "--results-dir", str(self.results), "--apply")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        rows = [json.loads(line) for line in self.parents.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(rows[0]["section_path"], ["第一章 标题"])
        backups = list((self.extract / "_backup").glob("section-path-*/parents.jsonl"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.before)


class AssetQualityParseFailureTests(unittest.TestCase):
    """P0-3：损坏资产必须阻断；--strict 必须真的改变结论。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.results = Path(self.temp.name) / "results"
        (self.results / "single").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_corrupt_asset_is_critical(self):
        (self.results / "single" / "bad.json").write_text("{ not json", encoding="utf-8")
        out = self.results / "quality" / "asset-quality.json"
        proc = run_core("check_asset_quality.py", "--results-dir", str(self.results), "--output", str(out))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["errors"], 1)
        self.assertGreaterEqual(report["summary"]["critical"], 1)
        kinds = {issue["kind"] for asset in report["assets"] for issue in asset["issues"]}
        self.assertIn("asset_parse_failed", kinds)

    def test_strict_upgrades_warnings(self):
        write_json(
            self.results / "single" / "a.json",
            minimal_asset([argument("S001-A01", "论点", ["S001#C001-P0001"])]),
        )
        out = self.results / "quality" / "asset-quality.json"
        lenient = run_core("check_asset_quality.py", "--results-dir", str(self.results), "--output", str(out))
        self.assertEqual(lenient.returncode, 0, lenient.stdout + lenient.stderr)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["critical"], 0)
        self.assertGreaterEqual(report["summary"]["warnings"], 1)
        strict = run_core("check_asset_quality.py", "--results-dir", str(self.results), "--output", str(out), "--strict")
        self.assertEqual(strict.returncode, 1, "--strict 必须把 warning 升级为失败")


class AuditAndEvaluationTruthTests(unittest.TestCase):
    """P2：审计 loaded 与边界复核分数必须反映真实数据，不能写死。"""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_audit_loaded_reflects_empty_text(self):
        from core.audit_reading import audit_file

        path = self.root / "parents.jsonl"
        write_jsonl(
            path,
            [
                {"chunk_id": "PA001", "chapter_id": "C001", "text": "正文。", "char_count": 3},
                {"chunk_id": "PA002", "chapter_id": "C002", "text": "", "char_count": 0},
            ],
        )
        report = audit_file(path)
        self.assertEqual(report["total_chunks"], 2)
        self.assertEqual(report["loaded_chunks"], 1)
        self.assertFalse(report["chunks"][1]["loaded"])
        self.assertTrue(report["chunks"][1]["load_problem"])

    def test_audit_loaded_detects_char_count_mismatch(self):
        from core.audit_reading import audit_file

        path = self.root / "parents.jsonl"
        write_jsonl(path, [{"chunk_id": "PA001", "chapter_id": "C001", "text": "正文。", "char_count": 99}])
        report = audit_file(path)
        self.assertEqual(report["loaded_chunks"], 0)

    def test_boundary_review_without_report_is_not_applicable(self):
        from core.evaluate_assets import boundary_review_check

        check = boundary_review_check(None)
        self.assertIsNone(check["score"])
        self.assertFalse(check["applicable"])

    def test_boundary_review_uses_real_counts(self):
        from core.evaluate_assets import boundary_review_check

        clean = boundary_review_check({"sources": [{"source_id": "S001", "parent_count": 10, "parent_bad_end_count": 2, "parent_bad_end_suspicious": 0}]})
        self.assertEqual(clean["score"], 1.0)
        dirty = boundary_review_check({"sources": [{"source_id": "S001", "parent_count": 10, "parent_bad_end_count": 4, "parent_bad_end_suspicious": 2}]})
        self.assertEqual(dirty["score"], 0.8)
        self.assertTrue(dirty["applicable"])

    def test_low_overlap_count_prefers_full_per_file_counts(self):
        from core.evaluate_assets import low_overlap_count

        report = {
            "per_file": {"single/a.json": {"low_overlap": 57}},
            "low_overlap_items": [{"file": "single/a.json"}] * 40,
            "items_truncated": {"low_overlap_items": True},
        }
        stats = low_overlap_count(report, "single/a.json", "X/single/a.json")
        self.assertEqual(stats["count"], 57)
        self.assertFalse(stats["truncated"])
        legacy = low_overlap_count({"low_overlap_items": [{"file": "single/a.json"}] * 40, "items_truncated": {"low_overlap_items": True}}, "single/a.json", "X")
        self.assertEqual(legacy["count"], 40)
        self.assertTrue(legacy["truncated"], "退回截断明细时必须标注可能偏低")


if __name__ == "__main__":
    unittest.main()
