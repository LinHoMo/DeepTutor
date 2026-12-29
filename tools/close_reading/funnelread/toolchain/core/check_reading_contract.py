#!/usr/bin/env python3
"""校验阅读契约：full 必须 100% 章节有处置，thematic 必须目标章节读完。

`reading_coverage` 只证明父块被加载，`citation_coverage` 只证明论点引用了哪些章；
本检查回答的是“这本书到底读了多少、哪些章是背景/排除/未读”。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import asset_files  # noqa: E402
from lib.reading_contract import validate_asset_contract  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    if not results_dir.is_dir():
        raise SystemExit(f"结果目录不存在：{results_dir}")
    assets = []
    for path in asset_files(results_dir):
        try:
            assets.append(validate_asset_contract(json.loads(path.read_text(encoding="utf-8")), results_dir) | {"file": str(path)})
        except (OSError, ValueError, KeyError) as exc:
            # P1-2：解析失败不能记为"不适用"悄悄放过，必须计 critical 并阻断。
            assets.append(
                {
                    "file": str(path),
                    "applicable": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "issues": [
                        {"severity": "critical", "code": "asset_parse_failed", "detail": f"{type(exc).__name__}: {exc}"}
                    ],
                }
            )

    critical = [issue for asset in assets for issue in asset.get("issues", []) if issue.get("severity") == "critical"]
    zero_ref = [
        (asset.get("file"), row)
        for asset in assets
        for row in ((asset.get("claim_conversion") or {}).get("zero_ref_chapters") or [])
    ]
    unacknowledged = [(file, row) for file, row in zero_ref if not row.get("acknowledged")]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "assets": assets,
        "summary": {
            "assets": len(assets),
            "applicable": sum(1 for asset in assets if asset.get("applicable")),
            "critical": len(critical),
            "warnings": sum(1 for asset in assets for issue in asset.get("issues", []) if issue.get("severity") == "warning"),
            "errors": sum(1 for asset in assets if asset.get("error")),
            "claim_conversion_review": len(unacknowledged),
            "claim_conversion_acknowledged": len(zero_ref) - len(unacknowledged),
        },
    }
    output = args.output or results_dir / "quality" / "reading-contract.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"reading-contract: assets={report['summary']['assets']} applicable={report['summary']['applicable']} "
        f"critical={report['summary']['critical']} warnings={report['summary']['warnings']} "
        f"claim_conversion_review={report['summary']['claim_conversion_review']} -> {output}"
    )
    for asset in assets:
        for issue in asset.get("issues", []):
            if issue.get("severity") == "critical":
                print(f"FAILED {asset.get('file')}: {issue.get('detail')}")
    for file, row in unacknowledged:
        print(
            f"REVIEW {file}: {row['chapter_id']} 有 {row['claims']} 条章节级 claim 但引用为 0，且处置理由未解释"
            f"（样例 {'/'.join(row.get('sample_claim_ids') or [])}）"
        )
    return 1 if critical else 0


if __name__ == "__main__":
    raise SystemExit(main())
