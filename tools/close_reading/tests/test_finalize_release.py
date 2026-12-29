"""finalize_release：release manifest 与 best 指针原子更新测试。"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # 子进程输出统一 UTF-8，父进程按 UTF-8 解码

sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.prepare_book import prepare_book  # noqa: E402
from export import finalize_release  # noqa: E402
from test_schema_1_3 import asset_1_3  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class FinalizeReleaseTests(unittest.TestCase):
    def make_results(self, temp: Path) -> tuple[Path, Path, Path]:
        results = temp / "results"
        extract = results / "extracted" / "plain"
        prepare_book(ROOT / "tests/fixtures/plain-text/book.md", extract, "S900", title="纯文本样本")
        manifest_sha = sha256(extract / "manifest.json")
        asset = asset_1_3()
        asset["metadata"]["reading_contract"]["source_manifest_sha256"] = manifest_sha
        (extract / "quality").mkdir(parents=True, exist_ok=True)
        chapters = [
            {"chapter_id": "C001", "status": "empty", "reason": "标题章无正文"},
            {"chapter_id": "C002", "status": "read_cited", "cited_by": ["S900-A01", "S900-A02"]},
            {"chapter_id": "C003", "status": "read_cited", "cited_by": ["S900-A03"]},
            {"chapter_id": "C004", "status": "read_cited", "cited_by": ["S900-A04"]},
        ]
        write_json(
            extract / "quality" / "chapter-disposition.json",
            {"source_id": "S900", "source_manifest_sha256": manifest_sha, "chapters": chapters},
        )
        snapshot = results / "reanalysis" / "v2" / "asset.json"
        delivery = results / "single" / "asset.json"
        write_json(snapshot, asset)
        snapshot.with_suffix(".md").write_text("# 测试报告\n\n## 核心论点\n\n1. **论点** 正文。\n", encoding="utf-8")
        delivery.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snapshot, delivery)
        shutil.copy2(snapshot.with_suffix(".md"), delivery.with_suffix(".md"))
        quality = results / "quality"
        write_json(quality / "checks-summary.json", {"profile": "audit", "summary": {"total": 1, "passed": 1, "failed": 0}})
        write_json(quality / "asset-quality.json", {"assets": [{"file": str(delivery), "issues": []}], "summary": {"critical": 0}})
        write_json(
            quality / "reading-contract.json",
            {"assets": [{"file": str(delivery), "pass": True, "issues": []}], "summary": {"critical": 0}},
        )
        write_json(
            quality / "report-consistency.json",
            {"assets": [{"asset": str(delivery), "count_diffs": []}], "summary": {"count_mismatch": 0, "reference_drift": 1}},
        )
        write_json(quality / "reference-integrity.json", {"summary": {"pass": True}})
        write_json(quality / "evidence-relevance.json", {"summary": {"number_mismatch": 0, "possible_contradiction": 0}})
        return results, snapshot, delivery

    def test_promotes_release_and_best(self):
        with tempfile.TemporaryDirectory() as temp:
            results, snapshot, delivery = self.make_results(Path(temp))
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "funnelread" / "toolchain" / "export" / "finalize_release.py"),
                    "--results-dir",
                    str(results),
                    "--source-id",
                    "S900",
                    "--version",
                    "v2",
                    "--asset",
                    str(snapshot),
                    "--report",
                    str(snapshot.with_suffix(".md")),
                    "--delivery-json",
                    str(delivery),
                    "--delivery-md",
                    str(delivery.with_suffix(".md")),
                    "--allow-representative-refs",
                    "--promote",
                    "--force",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=CHILD_ENV,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            release = results / "reanalysis" / "releases" / "S900" / "v2.json"
            self.assertTrue(release.is_file())
            manifest = json.loads(release.read_text(encoding="utf-8"))
            self.assertEqual(manifest["source_id"], "S900")
            self.assertEqual(manifest["reading_contract"]["scope"], "thematic")
            best = json.loads((results / "reanalysis" / "best.json").read_text(encoding="utf-8"))
            self.assertEqual(best["books"]["S900"]["best_version"], "v2")
            self.assertEqual(best["books"]["S900"]["reader_status"], "selftest")
            self.assertTrue(best["books"]["S900"]["release"].endswith("S900/v2.json"))

    def test_multi_release_promotes_best(self):
        import render_report  # noqa: E402

        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results"
            extract = results / "extracted" / "plain"
            prepare_book(ROOT / "tests/fixtures/plain-text/book.md", extract, "S900", title="纯文本样本")
            arg_a = copy.deepcopy(asset_1_3()["core_arguments"][0])
            arg_b = copy.deepcopy(arg_a)
            arg_b["argument_id"] = "S901-A01"
            arg_b["source_refs"] = ["S901#C001-P0001"]
            arg_b["basis_refs"] = ["S901#C001-P0001"]
            arg_b["evidence"] = [{"claim": arg_b["argument"], "source_refs": ["S901#C001-P0001"]}]
            multi = {
                "schema_version": "1.3",
                "mode": "multi",
                "metadata": {
                    "title": "两书整合",
                    "source_ids": ["S900", "S901"],
                    "asset_version": "m1",
                    "text_type": "mixed",
                    "extraction_status": "complete",
                    "missing_information": [],
                    "reference_policy": "引用为可定位锚点。",
                },
                "documents": [
                    {
                        "source_id": "S900",
                        "title": "书A",
                        "core_topic": {"question": "问", "conclusion": "答", "source_refs": ["S900#C002-P0001"]},
                        "core_arguments": [arg_a],
                        "extraction_status": "complete",
                    },
                    {
                        "source_id": "S901",
                        "title": "书B",
                        "core_topic": {"question": "问", "conclusion": "答", "source_refs": ["S901#C001-P0001"]},
                        "core_arguments": [arg_b],
                        "extraction_status": "complete",
                    },
                ],
                "category_list": [],
                "consensus_lib": [],
                "divergence_list": [],
                "integrated_framework": {
                    "core_topic": {"question": "问", "conclusion": "答", "source_refs": ["S900#C002-P0001"]},
                    "logic_framework": [{"step": 1, "title": "步", "summary": "摘", "source_refs": ["S900#C002-P0001"]}],
                    "audience": {"target_readers": ["测试"], "problems_solved": ["链路"]},
                },
                "action_guide": [],
                "limitations": [],
                "ai_usage": {
                    "applicable_scenarios": ["测试"],
                    "prerequisites": [],
                    "reasoning_boundaries": ["不得把夹具数字当事实"],
                    "complementary_contexts": [],
                },
                "application_boundary": {
                    "assumptions": [],
                    "applicable_contexts": ["测试"],
                    "excluded_contexts": ["真实决策"],
                    "source_refs": [],
                },
                "interpretations": [],
            }
            snapshot = results / "reanalysis" / "m1" / "整合.json"
            delivery = results / "multi" / "整合.json"
            write_json(snapshot, multi)
            snapshot.with_suffix(".md").write_text(render_report.render(multi, snapshot), encoding="utf-8")
            delivery.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snapshot, delivery)
            shutil.copy2(snapshot.with_suffix(".md"), delivery.with_suffix(".md"))
            quality = results / "quality"
            write_json(quality / "checks-summary.json", {"profile": "audit", "summary": {"total": 1, "passed": 1, "failed": 0}})
            write_json(quality / "asset-quality.json", {"assets": [{"file": str(delivery), "issues": []}], "summary": {"critical": 0}})
            write_json(
                quality / "reading-contract.json",
                {"assets": [{"file": str(delivery), "pass": True, "applicable": False, "issues": []}], "summary": {"critical": 0}},
            )
            write_json(
                quality / "report-consistency.json",
                {"assets": [{"asset": str(delivery), "count_diffs": []}], "summary": {"count_mismatch": 0, "version_mismatch": 0, "projection_mismatch": 0, "reference_drift": 0}},
            )
            write_json(quality / "reference-integrity.json", {"summary": {"pass": True}})
            write_json(quality / "evidence-relevance.json", {"summary": {"number_mismatch": 0, "possible_contradiction": 0}})
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "funnelread" / "toolchain" / "export" / "finalize_release.py"),
                    "--results-dir", str(results),
                    "--source-id", "MULTI",
                    "--version", "m1",
                    "--asset", str(snapshot),
                    "--report", str(snapshot.with_suffix(".md")),
                    "--delivery-json", str(delivery),
                    "--delivery-md", str(delivery.with_suffix(".md")),
                    "--promote", "--force",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=CHILD_ENV,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((results / "reanalysis" / "releases" / "MULTI" / "m1.json").is_file())
            best = json.loads((results / "reanalysis" / "best.json").read_text(encoding="utf-8"))
            self.assertEqual(best["books"]["MULTI"]["best_version"], "m1")
            self.assertIn("derived", best["books"]["MULTI"]["quality_label"])

    def test_representative_refs_must_be_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            results, snapshot, delivery = self.make_results(Path(temp))
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "funnelread" / "toolchain" / "export" / "finalize_release.py"),
                    "--results-dir",
                    str(results),
                    "--source-id",
                    "S900",
                    "--version",
                    "v2",
                    "--asset",
                    str(snapshot),
                    "--report",
                    str(snapshot.with_suffix(".md")),
                    "--delivery-json",
                    str(delivery),
                    "--delivery-md",
                    str(delivery.with_suffix(".md")),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=CHILD_ENV,
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("reference_drift", proc.stderr)

    def _run_in_process(self, results: Path, snapshot: Path, delivery: Path, extra=()) -> int:
        argv = [
            "finalize_release.py",
            "--results-dir", str(results),
            "--source-id", "S900",
            "--version", "v2",
            "--asset", str(snapshot),
            "--report", str(snapshot.with_suffix(".md")),
            "--delivery-json", str(delivery),
            "--delivery-md", str(delivery.with_suffix(".md")),
            "--allow-representative-refs",
            "--promote",
            "--force",
            *extra,
        ]
        with patch.object(sys, "argv", argv):
            return finalize_release.main()

    def _prepare_projection_fixture(self, temp_root: Path):
        # make_results 以传入 base 的 "results" 为结果目录；finalize 取 results.parent.parent 为 repo_root。
        base = temp_root / "workspace" / "project"
        results, snapshot, delivery = self.make_results(base)
        (results / "obsidian").mkdir(parents=True, exist_ok=True)
        repo_root = results.parent.parent
        packs_dir = repo_root / "packs" / "investing"
        write_json(packs_dir / "S900" / "capabilities.json", {"source_id": "S900", "cards": []})
        return results, snapshot, delivery

    def test_default_mode_does_not_run_projections(self):
        with tempfile.TemporaryDirectory() as temp:
            results, snapshot, delivery = self.make_results(Path(temp))

            def forbidden(*args, **kwargs):
                raise AssertionError("默认模式不应调用任何投影子进程")

            with patch.object(finalize_release.subprocess, "run", side_effect=forbidden):
                code = self._run_in_process(results, snapshot, delivery)
            self.assertEqual(code, 0)
            best = json.loads((results / "reanalysis" / "best.json").read_text(encoding="utf-8"))
            self.assertEqual(best["books"]["S900"]["best_version"], "v2")

    def test_orchestrate_happy_path_projects_all_and_promotes(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            results, snapshot, delivery = self._prepare_projection_fixture(temp_root)
            best_path = results / "reanalysis" / "best.json"
            write_json(best_path, {"books": {"OTHER": {"best_version": "v0"}}, "quality": {}, "limits": []})

            calls = []

            def fake_run(command, **kwargs):
                calls.append([str(part) for part in command])
                return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

            with patch.object(finalize_release.subprocess, "run", side_effect=fake_run):
                code = self._run_in_process(results, snapshot, delivery, extra=("--orchestrate",))

            self.assertEqual(code, 0)
            self.assertEqual(len(calls), 4, calls)  # report → vault → pack → promote 后重投影 vault
            self.assertIn("render_report.py", calls[0][1])
            self.assertIn("--asset", calls[0])
            self.assertIn("--out", calls[0])
            self.assertIn("render_vault.py", calls[1][1])
            self.assertIn("--results-dir", calls[1])
            self.assertIn("build_pack.py", calls[2][1])
            self.assertIn("--packs-dir", calls[2])
            self.assertIn("--results-dir", calls[2])
            # vault 绑定 best.json 哈希，promote 之后必须再投影一次
            self.assertIn("render_vault.py", calls[3][1])
            best = json.loads(best_path.read_text(encoding="utf-8"))
            self.assertEqual(best["books"]["S900"]["best_version"], "v2")
            self.assertEqual(best["books"]["OTHER"]["best_version"], "v0")

    def test_orchestrate_projection_failure_rolls_back_best(self):
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            results, snapshot, delivery = self._prepare_projection_fixture(temp_root)
            best_path = results / "reanalysis" / "best.json"
            write_json(
                best_path,
                {"books": {"S900": {"best_version": "v1", "note": "keep"}}, "quality": {}, "limits": []},
            )
            original = best_path.read_bytes()

            calls = []

            def fake_run(command, **kwargs):
                calls.append([str(part) for part in command])
                if any("render_vault.py" in part for part in command):
                    # 模拟投影步骤异常改写 best.json，验证回滚确实恢复到快照字节
                    best_path.write_bytes(b'{"books": {"S900": {"best_version": "corrupted"}}}\n')
                    return subprocess.CompletedProcess(command, 1, stdout="", stderr="vault projection failed")
                return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

            stderr = io.StringIO()
            with patch.object(finalize_release.subprocess, "run", side_effect=fake_run):
                with contextlib.redirect_stderr(stderr):
                    code = self._run_in_process(results, snapshot, delivery, extra=("--orchestrate",))

            self.assertEqual(code, 1)
            self.assertEqual(len(calls), 2, calls)  # report 成功、vault 失败即停止
            self.assertFalse(any("build_pack.py" in part for call in calls for part in call))
            self.assertEqual(best_path.read_bytes(), original)
            self.assertIn("vault", stderr.getvalue())
            self.assertIn("已回滚", stderr.getvalue())
            self.assertFalse((results / "reanalysis" / "releases" / "S900" / "v2.json").exists())

    def test_orchestrate_failure_rolls_back_projection_files(self):
        """回滚必须覆盖 report/vault/能力包，而不只是 best.json。

        否则旧 best 指向的哈希与磁盘上的投影不一致，check_best_pointer /
        check_vault 会继续红，"任一步失败则回滚"名不副实。
        """
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            results, snapshot, delivery = self._prepare_projection_fixture(temp_root)
            best_path = results / "reanalysis" / "best.json"
            write_json(
                best_path,
                {"books": {"S900": {"best_version": "v1"}}, "quality": {}, "limits": []},
            )
            report_path = snapshot.with_suffix(".md")
            note = results / "obsidian" / "books" / "S900 测试书.md"
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text("# 原始笔记\n", encoding="utf-8")
            pack_skill = results.parent.parent / "packs" / "investing" / "S900" / "SKILL.md"
            pack_skill.write_text("# 原始能力包\n", encoding="utf-8")
            delivery.write_text('{"delivery": "original"}\n', encoding="utf-8")
            delivery.with_suffix(".md").write_text("# 原始交付稿\n", encoding="utf-8")

            before = {
                path: path.read_bytes()
                for path in (best_path, report_path, note, pack_skill, delivery, delivery.with_suffix(".md"))
            }
            new_note = results / "obsidian" / "books" / "新增笔记.md"

            def fake_run(command, **kwargs):
                parts = [str(part) for part in command]
                if any("render_report.py" in part for part in parts):
                    report_path.write_text("# 被改写的报告\n", encoding="utf-8")
                    return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")
                if any("render_vault.py" in part for part in parts):
                    note.write_text("# 被改写的笔记\n", encoding="utf-8")
                    new_note.write_text("# 投影新增\n", encoding="utf-8")
                    pack_skill.write_text("# 被改写的能力包\n", encoding="utf-8")
                    return subprocess.CompletedProcess(command, 1, stdout="", stderr="vault failed")
                return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

            stderr = io.StringIO()
            with patch.object(finalize_release.subprocess, "run", side_effect=fake_run):
                with contextlib.redirect_stderr(stderr):
                    code = self._run_in_process(
                        results, snapshot, delivery, extra=("--orchestrate", "--sync-delivery")
                    )

            self.assertEqual(code, 1)
            for path, content in before.items():
                self.assertEqual(path.read_bytes(), content, f"{path} 未回滚")
            self.assertFalse(new_note.exists(), "投影新增的文件必须在回滚时删除")


if __name__ == "__main__":
    unittest.main()
