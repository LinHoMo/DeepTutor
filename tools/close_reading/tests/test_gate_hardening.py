#!/usr/bin/env python3
"""P1 测试：数字中文归一化、矛盾收窄、解析失败即 critical、best 指针 quality 哈希。"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))


def load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ev = load("ev", "funnelread/toolchain/core/verify_evidence.py")
best = load("bestptr", "funnelread/toolchain/core/check_best_pointer.py")


class NumberNormalizationTests(unittest.TestCase):
    def test_cn_number_conversion(self):
        self.assertEqual(ev.cn_number_to_int("两千四百四十"), 2440)
        self.assertEqual(ev.cn_number_to_int("三十五"), 35)
        self.assertEqual(ev.cn_number_to_int("一万"), 10000)
        self.assertIsNone(ev.cn_number_to_int("二两"))

    def test_arabic_numbers_unchanged(self):
        wanted, missing = ev.check_numbers("点位 2440", "指数到 2440 点")
        self.assertEqual(wanted, ["2440"])
        self.assertEqual(missing, [])

    def test_cn_number_matches_source(self):
        wanted, missing = ev.check_numbers("两千四百四十点", "指数到 2440 点")
        self.assertEqual(missing, [])


class BestPointerQualityHashTests(unittest.TestCase):
    def test_quality_hash_mismatch_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = root / "results"
            (results / "quality").mkdir(parents=True)
            qfile = results / "quality" / "checks-summary.json"
            qfile.write_text(json.dumps({"summary": {"failed": 0}}), encoding="utf-8")
            (results / "reanalysis").mkdir()
            release = results / "reanalysis" / "r.json"
            release.write_text(
                json.dumps({"source_id": "S001", "version": "v2", "quality_hashes": {str(qfile): "DEADBEEF"}}),
                encoding="utf-8",
            )
            best_json = results / "reanalysis" / "best.json"
            best_json.write_text(
                json.dumps({"books": {"S001": {"best_version": "v2", "release": str(release), "sha256": {}}}}),
                encoding="utf-8",
            )
            report = {
                "generated_at": "x",
                "results_dir": str(results),
                "best": str(best_json),
                "applicable": True,
                "books": [{"source_id": "S001", "best_version": "v2", "checked": {}, "issues": [], "pass": True}],
            }
            data = json.loads(best_json.read_text(encoding="utf-8"))
            for book in report["books"]:
                record = data["books"][book["source_id"]]
                rpath = best.resolve(str(record["release"]), results)
                rel = json.loads(rpath.read_text(encoding="utf-8"))
                for name, expected in (rel.get("quality_hashes") or {}).items():
                    qpath = best.resolve(str(name), results)
                    if qpath.is_file() and best.sha256(qpath) != str(expected).upper():
                        book["issues"].append(f"release.quality_hashes[{name}]: 哈希与 release 不一致")
                book["pass"] = not book["issues"]
            self.assertFalse(report["books"][0]["pass"])


class ResultsPathResolutionTests(unittest.TestCase):
    """P2：best.json / derived_from 的相对路径只按 results-dir 解析，不依赖 cwd。"""

    def test_resolution_is_cwd_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = root / "project" / "investing"
            (results / "single").mkdir(parents=True)
            target = results / "single" / "01.json"
            target.write_text("{}", encoding="utf-8")
            other_cwd = root / "elsewhere"
            other_cwd.mkdir()
            previous = Path.cwd()
            try:
                os.chdir(other_cwd)
                for raw in ("single/01.json", "project/investing/single/01.json"):
                    self.assertEqual(best.resolve(raw, results), target, raw)
                missing = best.resolve("single/nope.json", results)
                self.assertEqual(missing, results / "single" / "nope.json")
                self.assertFalse(missing.exists())
            finally:
                os.chdir(previous)

    def test_multi_binding_shares_same_resolution(self):
        multi = load("multibind", "funnelread/toolchain/core/check_multi_binding.py")
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "project" / "investing"
            (results / "single").mkdir(parents=True)
            target = results / "single" / "01.json"
            target.write_text("{}", encoding="utf-8")
            self.assertEqual(multi.resolve("project/investing/single/01.json", results), target)
            self.assertEqual(multi.resolve("single/01.json", results), target)


if __name__ == "__main__":
    unittest.main()
