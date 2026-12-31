#!/usr/bin/env python3
"""Compute objective, reproducible proxy scores for FunnelRead asset quality."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import asset_files, load_json  # noqa: E402
from lib.source_registry import discover_sources  # noqa: E402


def low_overlap_count(evidence_report: Dict[str, Any], normalized: str, absolute: str) -> Dict[str, Any]:
    """本资产的低分证据条数：优先用完整逐文件计数，退回截断明细时显式标注。

    `low_overlap_items` 只保留前 40 条；直接拿它算分会把"低分证据很多"的资产
    算成高分。这里优先读 `per_file`（完整计数），没有时才用明细并注明可能偏低。
    """
    per_file = evidence_report.get("per_file") or {}
    row = per_file.get(normalized) or per_file.get(absolute)
    if isinstance(row, dict) and "low_overlap" in row:
        return {"count": int(row["low_overlap"]), "truncated": False, "source": "per_file"}
    items = [
        item for item in evidence_report.get("low_overlap_items", [])
        if str(item.get("file", "")).replace("\\", "/") in {normalized, absolute}
    ]
    truncated = bool((evidence_report.get("items_truncated") or {}).get("low_overlap_items"))
    return {"count": len(items), "truncated": truncated, "source": "low_overlap_items"}


def boundary_review_check(chunk_report: Dict[str, Any] | None) -> Dict[str, Any]:
    """父块边界复核：读 chunk-inspection 的真实分类计数，不再写死 0.5。

    没有报告/没有来源时给 None（不适用），而不是编一个假分数。
    """
    sources = (chunk_report or {}).get("sources") or []
    if not sources:
        return {
            "score": None,
            "applicable": False,
            "detail": "not applicable: 缺少 chunk-inspection.json 或其中没有来源，未做边界复核",
        }
    parents = sum(int(item.get("parent_count", 0)) for item in sources)
    suspicious = sum(int(item.get("parent_bad_end_suspicious", 0)) for item in sources)
    bad_end = sum(int(item.get("parent_bad_end_count", 0)) for item in sources)
    score = 1.0 if suspicious == 0 else max(0.0, round(1 - suspicious / max(1, parents), 4))
    return {
        "score": score,
        "applicable": True,
        "detail": (
            f"{bad_end} 个父块末字非句读，其中 {suspicious} 个归为 suspicious（其余为标题/署名/版权页/图表说明）；"
            f"父块总数 {parents}。硬切已检测并披露，未改写原文补齐缺失字符"
        ),
        "sources": {str(item.get("source_id")): item.get("parent_bad_end_count") for item in sources},
        "suspicious_by_source": {str(item.get("source_id")): item.get("parent_bad_end_suspicious", 0) for item in sources},
    }


def score_asset(path: Path, ref_report: Dict[str, Any], evidence_report: Dict[str, Any], results_dir: Path) -> Dict[str, Any]:
    data = load_json(path)
    try:
        relative = str(path.relative_to(results_dir))
    except ValueError:
        relative = str(path)
    normalized = relative.replace("\\", "/")
    ref_entry = next(
        (item for item in ref_report["assets"] if str(item["file"]).replace("\\", "/") == normalized),
        {"total_refs": 0, "missing_refs": []},
    )
    evidence_stats = low_overlap_count(evidence_report, normalized, str(path).replace("\\", "/"))
    low_overlap = evidence_stats["count"]
    arguments = data.get("core_arguments", [])
    mode = data.get("mode")
    if mode == "multi":
        arguments = [arg for doc in data.get("documents", []) for arg in doc.get("core_arguments", [])]
    coverage = data.get("metadata", {}).get("reading_coverage", {})
    budget_exception = data.get("metadata", {}).get("argument_budget_exception") or {}
    budget_limit = 16
    if isinstance(budget_exception, dict) and budget_exception.get("reason"):
        try:
            budget_limit = max(16, int(budget_exception.get("approved_limit", 20)))
        except (TypeError, ValueError):
            budget_limit = 20
    if not isinstance(budget_exception, dict):
        budget_exception = {}
    checks = {
        "ref_existence": {
            "score": 1.0 if not ref_entry["missing_refs"] else 0.0,
            "detail": f"{ref_entry['total_refs']} refs, {len(ref_entry['missing_refs'])} missing",
        },
        "evidence_relevance": {
            "score": 1.0 if not low_overlap else max(0.0, 1.0 - low_overlap / max(1, len(arguments))),
            "detail": (
                f"{low_overlap} low-overlap claims / {len(arguments)} arguments"
                + (
                    "（明细列表被截断，计数可能偏低）"
                    if evidence_stats["truncated"]
                    else ""
                )
            ),
            "count_source": evidence_stats["source"],
            "truncated": evidence_stats["truncated"],
        },
        "reading_coverage": {
            "score": 1.0 if coverage.get("complete") else 0.0,
            "detail": f"{coverage.get('covered_chunks', 0)}/{coverage.get('total_chunks', 0)} parent chunks",
        },
        "argument_budget": {
            "score": 1.0 if 3 <= len(arguments) <= budget_limit else 0.5,
            "detail": (
                f"{len(arguments)} arguments; limit {budget_limit}"
                + (" (argument_budget_exception)" if budget_limit > 16 else "")
                + "; methodology target 3-5 for short texts, layered budget for books"
            ),
        },
        "boundary_disclosure": {
            "score": 1.0 if data.get("limitations") and data.get("ai_usage", {}).get("reasoning_boundaries") else 0.0,
            "detail": f"{len(data.get('limitations', []))} limitations",
        },
    }
    total = round(sum(item["score"] for item in checks.values()) / len(checks), 4)
    return {"file": relative, "mode": mode, "checks": checks, "score": total}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    ref_report = load_json(args.results_dir / "quality/reference-integrity.json")
    evidence_report = load_json(args.results_dir / "quality/evidence-relevance.json")
    files = asset_files(args.results_dir)
    assets = [score_asset(path, ref_report, evidence_report, args.results_dir) for path in files]
    chunk_path = args.results_dir / "quality/chunk-inspection.json"
    chunk_report = load_json(chunk_path) if chunk_path.is_file() else None
    heading_reports = [
        path for path in (
            extracted / "heading-provenance.json"
            for extracted in discover_sources(args.results_dir).values()
        )
        if path.is_file()
    ]
    if heading_reports:
        provenance_summaries = [load_json(path)["summary"] for path in heading_reports]
        heading_check = {
            "score": 1.0 if all(item.get("unmatched", 0) == 0 for item in provenance_summaries) else 0.5,
            "detail": provenance_summaries if len(provenance_summaries) > 1 else provenance_summaries[0],
        }
    else:
        heading_check = {
            "score": 1.0,
            "detail": "not applicable: no source required manual heading provenance",
        }
    pipeline_checks = {
        "chunk_boundary_review": boundary_review_check(chunk_report),
        "heading_provenance": heading_check,
    }
    # None = 不适用：不参与均值，也不当成 0 分或假分数。
    scored = [item["score"] for item in pipeline_checks.values() if isinstance(item.get("score"), (int, float))]
    mean_pipeline = round(sum(scored) / len(scored), 4) if scored else None
    mean_asset = round(sum(item["score"] for item in assets) / len(assets), 4) if assets else 0
    report = {
        "method": "proxy metrics; not a substitute for human fact-checking",
        "assets": assets,
        "pipeline_checks": pipeline_checks,
        "summary": {
            "asset_count": len(assets),
            "mean_asset_score": mean_asset,
            "mean_pipeline_score": mean_pipeline,
            "pipeline_checks_not_applicable": [
                name for name, item in pipeline_checks.items() if not isinstance(item.get("score"), (int, float))
            ],
            "overall_score": round((mean_asset + mean_pipeline) / 2, 4) if mean_pipeline is not None else mean_asset,
            "all_refs_valid": ref_report["summary"]["pass"],
            "low_overlap_claims": evidence_report["summary"]["low_overlap"],
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for item in assets:
        print(f"{item['file']}: {item['score']}")
    print(f"mean={report['summary']['mean_asset_score']} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
