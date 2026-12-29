#!/usr/bin/env python3
"""校验 multi 派生层与单书资产的绑定关系。

multi 不是独立生成物：`documents[].core_arguments` 是单书资产的选录副本。
本脚本回答两个问题：

1. `metadata.derived_from` 记录的资产版本/哈希是否仍是当前单书资产；
2. 选录论点的正文、引用、证据、section_path 等字段是否仍与单书资产逐项一致。

任何一项漂移都失败——避免“单书改了、整合层还是旧的，但审计仍绿灯”。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import sha256_file as sha256  # noqa: E402  哈希唯一实现（兼容旧名）
from lib.source_registry import resolve_results_path  # noqa: E402

FIELDS = (
    "argument",
    "source_refs",
    "evidence",
    "section_path",
    "confidence_basis",
    "counter_evidence",
    "statement_type",
    "confidence",
    "evidence_type",
    "basis_refs",
)


def resolve(raw: str, results_dir: Path) -> Path:
    """只按显式 results-dir 解析（不依赖 cwd）；找不到时返回 results_dir/raw 供报错。"""
    return resolve_results_path(raw, results_dir)


def check_asset(multi_path: Path, results_dir: Path) -> Dict[str, Any]:
    issues: List[str] = []
    try:
        multi = json.loads(multi_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"file": str(multi_path), "issues": [f"无法解析：{type(exc).__name__}: {exc}"], "pass": False}

    derived = (multi.get("metadata") or {}).get("derived_from")
    if not isinstance(derived, list) or not derived:
        return {"file": str(multi_path), "issues": ["缺少 metadata.derived_from"], "pass": False}

    docs = {str(doc.get("source_id")): doc for doc in multi.get("documents") or []}
    sources = []
    for entry in derived:
        sid = str(entry.get("source_id") or "")
        if sid not in docs:
            issues.append(f"{sid}: documents 中缺少该来源")
            continue
        asset_path = resolve(str(entry.get("asset") or ""), results_dir)
        if not asset_path.is_file():
            issues.append(f"{sid}: 单书资产不存在 {asset_path}")
            continue
        actual_hash = sha256(asset_path)
        expected_hash = str(entry.get("asset_sha256") or "").upper()
        source_issues = []
        if actual_hash != expected_hash:
            source_issues.append(f"asset_sha256 {actual_hash} != derived_from {expected_hash}")
        full = json.loads(asset_path.read_text(encoding="utf-8"))
        full_args = {str(a.get("argument_id")): a for a in full.get("core_arguments") or []}
        doc_args = {str(a.get("argument_id")): a for a in docs[sid].get("core_arguments") or []}
        selected = [str(aid) for aid in entry.get("argument_ids") or []]
        if len(selected) != len(set(selected)):
            source_issues.append("argument_ids 有重复")
        for aid in selected:
            if aid not in full_args:
                source_issues.append(f"{aid}: 单书资产中不存在")
                continue
            if aid not in doc_args:
                source_issues.append(f"{aid}: multi documents 中不存在")
                continue
            for field in FIELDS:
                if field not in full_args[aid]:
                    source_issues.append(f"{aid}.{field}: 单书资产缺字段")
                elif field not in doc_args[aid]:
                    source_issues.append(f"{aid}.{field}: multi 缺字段")
                elif full_args[aid][field] != doc_args[aid][field]:
                    source_issues.append(f"{aid}.{field}: 与单书资产不一致")
        extra = sorted(set(doc_args) - set(selected))
        if extra:
            source_issues.append(f"multi 含未登记论点：{', '.join(extra)}")
        sources.append(
            {
                "source_id": sid,
                "asset": str(asset_path),
                "asset_version": entry.get("asset_version"),
                "sha256": actual_hash,
                "arguments_checked": len(selected),
                "issues": source_issues,
                "pass": not source_issues,
            }
        )
        issues.extend(f"{sid}: {item}" for item in source_issues)

    return {"file": str(multi_path), "sources": sources, "issues": issues, "pass": not issues}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    assets = [check_asset(path, results_dir) for path in sorted((results_dir / "multi").glob("*.json"))]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "assets": assets,
        "summary": {"assets": len(assets), "failed": sum(1 for asset in assets if not asset["pass"])},
    }
    output = args.output or results_dir / "quality" / "multi-binding.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"multi-binding: assets={report['summary']['assets']} failed={report['summary']['failed']} -> {output}")
    for asset in assets:
        for issue in asset["issues"]:
            print(f"FAILED {Path(asset['file']).name}: {issue}")
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
