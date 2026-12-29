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


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def argument() -> dict:
    return {
        "argument_id": "S001-A01",
        "argument": "测试论点。",
        "source_refs": ["S001#C001-P0001"],
        "evidence": [{"claim": "测试证据。", "source_refs": ["S001#C001-P0001"]}],
        "section_path": ["第1章"],
        "confidence_basis": "单章单段。",
        "counter_evidence": [],
        "statement_type": "综合归纳",
        "confidence": "中",
        "evidence_type": "原文陈述",
        "basis_refs": ["S001#C001-P0001"],
    }


class MultiBindingTests(unittest.TestCase):
    def make_fixture(self, temp: Path, *, text: str = "测试论点。") -> Path:
        single = temp / "single" / "01.json"
        write_json(
            single,
            {
                "schema_version": "1.3",
                "mode": "single",
                "metadata": {"source_ids": ["S001"], "title": "t", "asset_version": "v1"},
                "core_arguments": [argument()],
            },
        )
        sha = hashlib.sha256(single.read_bytes()).hexdigest()
        multi_arg = argument()
        multi_arg["argument"] = text
        write_json(
            temp / "multi" / "两书整合.json",
            {
                "schema_version": "1.1",
                "mode": "multi",
                "metadata": {
                    "source_ids": ["S001"],
                    "title": "m",
                    "derived_from": [
                        {
                            "source_id": "S001",
                            "asset": "single/01.json",
                            "asset_version": "v1",
                            "asset_sha256": sha,
                            "argument_ids": ["S001-A01"],
                        }
                    ],
                },
                "documents": [
                    {
                        "source_id": "S001",
                        "title": "t",
                        "core_topic": "c",
                        "extraction_status": "complete",
                        "core_arguments": [multi_arg],
                    }
                ],
            },
        )
        return temp / "multi" / "两书整合.json"

    def run_check(self, results: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "core" / "check_multi_binding.py"),
                "--results-dir",
                str(results),
                "--output",
                str(results / "quality" / "multi-binding.json"),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_matching_copy_passes(self):
        with tempfile.TemporaryDirectory() as raw:
            results = Path(raw)
            self.make_fixture(results)
            proc = self.run_check(results)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_text_drift_fails(self):
        with tempfile.TemporaryDirectory() as raw:
            results = Path(raw)
            self.make_fixture(results, text="被改过的论点。")
            proc = self.run_check(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("argument: 与单书资产不一致", proc.stdout)

    def test_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as raw:
            results = Path(raw)
            multi_path = self.make_fixture(results)
            data = json.loads(multi_path.read_text(encoding="utf-8"))
            data["metadata"]["derived_from"][0]["asset_sha256"] = "0" * 64
            write_json(multi_path, data)
            proc = self.run_check(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("asset_sha256", proc.stdout)

    def test_missing_binding_fails(self):
        with tempfile.TemporaryDirectory() as raw:
            results = Path(raw)
            multi_path = self.make_fixture(results)
            data = json.loads(multi_path.read_text(encoding="utf-8"))
            data["metadata"].pop("derived_from")
            write_json(multi_path, data)
            proc = self.run_check(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("缺少 metadata.derived_from", proc.stdout)


    def test_repo_relative_asset_path_resolves_without_cwd(self):
        """P2：路径只按显式 results-dir 解析，换 cwd 结论不变。"""
        with tempfile.TemporaryDirectory() as raw:
            results = Path(raw) / "project" / "investing"
            multi_path = self.make_fixture(results)
            data = json.loads(multi_path.read_text(encoding="utf-8"))
            data["metadata"]["derived_from"][0]["asset"] = "project/investing/single/01.json"
            write_json(multi_path, data)
            elsewhere = Path(raw) / "elsewhere"
            elsewhere.mkdir()
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "core" / "check_multi_binding.py"),
                    "--results-dir",
                    str(results),
                    "--output",
                    str(results / "quality" / "multi-binding.json"),
                ],
                cwd=elsewhere,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_unresolvable_asset_path_reports_explicitly(self):
        with tempfile.TemporaryDirectory() as raw:
            results = Path(raw)
            multi_path = self.make_fixture(results)
            data = json.loads(multi_path.read_text(encoding="utf-8"))
            data["metadata"]["derived_from"][0]["asset"] = "single/does-not-exist.json"
            write_json(multi_path, data)
            proc = self.run_check(results)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("单书资产不存在", proc.stdout)
            self.assertIn(str(results / "single" / "does-not-exist.json"), proc.stdout)


if __name__ == "__main__":
    unittest.main()
