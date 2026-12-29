#!/usr/bin/env python3
"""比较两版资产，判断新版是否真的比旧版好，而不是"改完就算"。

默认硬回归：论点数、被引用章节数、evidence 并集锚点数不能下降；论点最大
相似度不能上升；不能出现单论点主题；`section_path` 平均深度不能明显下降。
这些指标都能从 `lib.asset_metrics` 复算，不依赖临时报告。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import build_metrics, load_json  # noqa: E402


def metrics_for(path: Path, results_dir: Path) -> Dict[str, Any]:
    return build_metrics(load_json(path), results_dir)


def compare(old: Dict[str, Any], new: Dict[str, Any], depth_tolerance: float = 0.05) -> List[Dict[str, Any]]:
    old_m = old["metrics"]
    new_m = new["metrics"]
    regressions: List[Dict[str, Any]] = []

    def lower_is_worse(field: str, label: str) -> None:
        if new_m[field] < old_m[field]:
            regressions.append({"metric": label, "old": old_m[field], "new": new_m[field], "reason": "下降"})

    lower_is_worse("arguments", "arguments")
    lower_is_worse("chapters_cited", "chapters_cited")
    lower_is_worse("evidence_union_refs", "evidence_union_refs")

    if new_m["max_argument_similarity"] > old_m["max_argument_similarity"]:
        regressions.append(
            {
                "metric": "max_argument_similarity",
                "old": old_m["max_argument_similarity"],
                "new": new_m["max_argument_similarity"],
                "reason": "论点重复度上升",
            }
        )
    if new_m["singleton_themes"] > old_m["singleton_themes"]:
        regressions.append(
            {
                "metric": "singleton_themes",
                "old": old_m["singleton_themes"],
                "new": new_m["singleton_themes"],
                "reason": "出现单论点主题",
            }
        )
    if new_m["section_path_mean_depth"] < old_m["section_path_mean_depth"] - depth_tolerance:
        regressions.append(
            {
                "metric": "section_path_mean_depth",
                "old": old_m["section_path_mean_depth"],
                "new": new_m["section_path_mean_depth"],
                "reason": f"平均层级下降超过 {depth_tolerance}",
            }
        )
    return regressions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--new", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--depth-tolerance", type=float, default=0.05)
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    old = metrics_for(args.old, results_dir)
    new = metrics_for(args.new, results_dir)
    regressions = compare(old, new, args.depth_tolerance)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "old": {"file": str(args.old), "metrics": old["metrics"]},
        "new": {"file": str(args.new), "metrics": new["metrics"]},
        "deltas": {
            key: new["metrics"][key] - old["metrics"][key]
            for key in (
                "arguments",
                "chapters_cited",
                "evidence_union_refs",
                "max_argument_similarity",
                "singleton_themes",
                "section_path_mean_depth",
            )
        },
        "regressions": regressions,
        "verdict": "pass" if not regressions else "regressed",
    }
    output = args.output or results_dir / "quality" / "asset-comparison.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"compare-assets: verdict={report['verdict']} regressions={len(regressions)} -> {output}")
    for item in regressions:
        print(f"  REGRESSION {item['metric']}: {item['old']} -> {item['new']} ({item['reason']})")
    return 0 if not regressions else 1


if __name__ == "__main__":
    raise SystemExit(main())
