"""阅读契约：full/thematic、章节处置与 legacy 兼容测试。"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "funnelread" / "toolchain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.reading_contract import validate_asset_contract  # noqa: E402
from core.prepare_book import prepare_book  # noqa: E402
from test_schema_1_3 import asset_1_3  # noqa: E402


def manifest_hash(extract_dir: Path) -> str:
    return hashlib.sha256((extract_dir / "manifest.json").read_bytes()).hexdigest().upper()


def disposition_for(asset: dict) -> dict:
    cited_by: dict[str, list[str]] = {}
    for argument in asset["core_arguments"]:
        for ref in argument.get("source_refs") or []:
            if "#C" not in ref:
                continue
            chapter = ref.split("#", 1)[1].split("-", 1)[0]
            cited_by.setdefault(chapter, []).append(argument["argument_id"])
    chapters = []
    for chapter_id in ("C001", "C002", "C003", "C004"):
        if chapter_id == "C001":
            chapters.append({"chapter_id": chapter_id, "status": "empty", "reason": "标题章无正文"})
        else:
            chapters.append(
                {
                    "chapter_id": chapter_id,
                    "status": "read_cited",
                    "cited_by": sorted(set(cited_by.get(chapter_id, []))),
                }
            )
    return chapters


class ReadingContractTests(unittest.TestCase):
    def make_case(self, temp: Path, full: bool = False) -> tuple[Path, dict]:
        results_dir = temp / "results"
        extract_dir = results_dir / "extracted" / "plain"
        prepare_book(ROOT / "tests/fixtures/plain-text/book.md", extract_dir, "S900", title="纯文本样本")
        asset = asset_1_3()
        asset["metadata"]["reading_contract"]["source_manifest_sha256"] = manifest_hash(extract_dir)
        asset["metadata"]["reading_contract"]["chapter_disposition_file"] = "quality/chapter-disposition.json"
        if full:
            asset["metadata"]["reading_contract"]["scope"] = "full"
            asset["metadata"]["reading_contract"]["target_chapters"] = []
            asset["metadata"]["reading_contract"]["target_themes"] = []
        (extract_dir / "quality").mkdir(parents=True, exist_ok=True)
        disposition = {
            "source_id": "S900",
            "source_manifest_sha256": manifest_hash(extract_dir),
            "chapters": disposition_for(asset),
        }
        (extract_dir / "quality" / "chapter-disposition.json").write_text(
            json.dumps(disposition, ensure_ascii=False), encoding="utf-8"
        )
        (results_dir / "single").mkdir(parents=True, exist_ok=True)
        asset_path = results_dir / "single" / "asset.json"
        asset_path.write_text(json.dumps(asset, ensure_ascii=False), encoding="utf-8")
        return asset_path, asset

    def test_thematic_targets_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            _, asset = self.make_case(Path(temp))
            report = validate_asset_contract(asset, Path(temp) / "results")
            self.assertTrue(report["pass"], report["issues"])

    def _write_inventory(self, results_dir: Path, chapter_id: str, claims: int) -> None:
        quality = results_dir / "quality"
        quality.mkdir(parents=True, exist_ok=True)
        (quality / "claim-inventory.json").write_text(
            json.dumps(
                {
                    "sources": {
                        "S900": {
                            chapter_id: {
                                "claims": claims,
                                "claim_ids": [f"S900-A{i:02d}" for i in range(1, claims + 1)],
                            }
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def test_claim_conversion_flags_zero_ref_with_template_reason(self):
        """有 claim 却零引用、处置理由又是模板句时，必须进入 review（但不阻断）。"""
        with tempfile.TemporaryDirectory() as temp:
            asset_path, asset = self.make_case(Path(temp), full=True)
            results_dir = asset_path.parent.parent
            # 去掉对 C003 的全部引用，让该章变成零引用
            for argument in asset["core_arguments"]:
                argument["source_refs"] = [ref for ref in argument.get("source_refs") or [] if "#C003-" not in ref]
                for evidence in argument.get("evidence") or []:
                    evidence["source_refs"] = [ref for ref in evidence.get("source_refs") or [] if "#C003-" not in ref]
            path = results_dir / "extracted" / "plain" / "quality" / "chapter-disposition.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            for row in data["chapters"]:
                if row["chapter_id"] == "C003":
                    row["reason"] = "全书精读已读此章；作为背景吸收，未单独支撑全书级论点。"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            self._write_inventory(results_dir, "C003", 6)

            report = validate_asset_contract(asset, results_dir)
            conversion = report["claim_conversion"]
            self.assertTrue(conversion["available"])
            self.assertEqual(conversion["unacknowledged_count"], 1)
            self.assertEqual(conversion["zero_ref_chapters"][0]["chapter_id"], "C003")
            self.assertTrue(report["pass"], "诊断只列 review，不应阻断")

    def test_claim_conversion_accepts_specific_reason(self):
        """同一章若在处置文件里写了具体理由，则视为已解释，不再计入 review。"""
        with tempfile.TemporaryDirectory() as temp:
            asset_path, asset = self.make_case(Path(temp), full=True)
            results_dir = asset_path.parent.parent
            for argument in asset["core_arguments"]:
                argument["source_refs"] = [ref for ref in argument.get("source_refs") or [] if "#C003-" not in ref]
                for evidence in argument.get("evidence") or []:
                    evidence["source_refs"] = [ref for ref in evidence.get("source_refs") or [] if "#C003-" not in ref]
            path = results_dir / "extracted" / "plain" / "quality" / "chapter-disposition.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            for row in data["chapters"]:
                if row["chapter_id"] == "C003":
                    row["reason"] = "该章是当期时评，判断绑定当时点位，抽象结论已由 C002 的论点承载。"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            self._write_inventory(results_dir, "C003", 6)

            report = validate_asset_contract(asset, results_dir)
            self.assertEqual(report["claim_conversion"]["unacknowledged_count"], 0)
            self.assertTrue(report["claim_conversion"]["zero_ref_chapters"][0]["acknowledged"])

    def test_full_rejects_inherited_unverified(self):
        with tempfile.TemporaryDirectory() as temp:
            asset_path, asset = self.make_case(Path(temp), full=True)
            path = asset_path.parent.parent / "extracted" / "plain" / "quality" / "chapter-disposition.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["chapters"][3]["status"] = "inherited_unverified"
            data["chapters"][3]["reason"] = "v2 未复核"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            report = validate_asset_contract(asset, asset_path.parent.parent)
            self.assertFalse(report["pass"])
            self.assertTrue(any(issue["kind"] == "reading_contract_full_unread" for issue in report["issues"]))

    def test_thematic_target_unread_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            asset_path, asset = self.make_case(Path(temp))
            path = asset_path.parent.parent / "extracted" / "plain" / "quality" / "chapter-disposition.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["chapters"][1]["status"] = "not_read"
            data["chapters"][1]["reason"] = "未读"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            report = validate_asset_contract(asset, asset_path.parent.parent)
            self.assertFalse(report["pass"])
            self.assertTrue(any(issue["kind"] == "reading_contract_target_unread" for issue in report["issues"]))

    def test_legacy_1_2_is_warning_not_failure(self):
        asset = copy.deepcopy(asset_1_3())
        asset["schema_version"] = "1.2"
        asset["metadata"].pop("reading_contract")
        asset["metadata"].pop("citation_coverage")
        report = validate_asset_contract(asset, ROOT)
        self.assertTrue(report["pass"])
        self.assertTrue(any(issue["kind"] == "reading_contract_missing" for issue in report["issues"]))


class MultiContractTests(unittest.TestCase):
    def test_multi_is_not_applicable_but_passes(self):
        result = validate_asset_contract(
            {"mode": "multi", "schema_version": "1.3", "metadata": {"source_ids": ["S900", "S901"]}},
            Path("."),
        )
        self.assertFalse(result["applicable"])
        self.assertTrue(result["pass"])
        self.assertEqual(result["issues"], [])


if __name__ == "__main__":
    unittest.main()
