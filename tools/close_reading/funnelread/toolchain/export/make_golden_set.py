#!/usr/bin/env python3
"""Build a review sheet of claims for human/assistant labelling.

输出 ``tests/golden/claims-golden.json``：15 条证据引述（S001 8 条、S002 7 条），
每条附所引段落原文（截断），label 留空待标注。标注口径见 ``tests/golden/README.md``。

用法：
    python scripts/export/make_golden_set.py --results-dir project/investing
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import asset_files  # noqa: E402
from core import verify_evidence  # noqa: E402

PER_BOOK = {"S001": 8, "S002": 7}
PASSAGE_CHARS = 260

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("tests/golden/claims-golden.json"))
    args = parser.parse_args()

    content_map: Dict[str, tuple] = {}
    for manifest in sorted(args.results_dir.glob("extracted/*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        source_id = data.get("source_id")
        if source_id:
            content_map[source_id] = verify_evidence.load_paragraphs(manifest.parent / "content.md")

    by_book: Dict[str, List[Dict]] = {}
    for path in asset_files(args.results_dir):  # 唯一实现：lib.source_registry
        data = json.loads(path.read_text(encoding="utf-8"))
        source_id = (data.get("metadata") or {}).get("source_ids", [""])[0]
        for location, claim in verify_evidence.iter_claims(data):
            entry = {
                "asset": str(path.relative_to(args.results_dir)),
                "location": location,
                "source_id": source_id,
                "claim": claim.get("claim", ""),
                "refs": claim.get("source_refs", []),
                "label": "",
                "annotator": "",
                "note": "",
            }
            paragraphs = content_map.get(source_id, ({}, {}))
            excerpts = []
            for ref in entry["refs"][:2]:
                text, kind = verify_evidence.resolve_text(ref, paragraphs[0], paragraphs[1])
                if kind != "unresolved":
                    excerpts.append(text.replace("\n", " ")[:PASSAGE_CHARS])
            entry["passages"] = excerpts
            by_book.setdefault(source_id, []).append(entry)

    picked: List[Dict] = []
    for source_id, count in PER_BOOK.items():
        rows = by_book.get(source_id, [])
        if not rows:
            continue
        stride = max(len(rows) // count, 1)
        chosen = rows[::stride][:count]
        for row in chosen:
            row["id"] = f"G{len(picked) + 1:02d}"
            picked.append(row)

    payload = {
        "schema_version": "1.0",
        "method": "确定性分层抽样（按书等距取），label 待标注；passages 为所引段落原文截断",
        "labels": ["明确支持", "部分支持", "不支持", "无法判断"],
        "items": picked,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"items={len(picked)} -> {args.output}")
    for item in picked:
        print(f"{item['id']} {item['source_id']} {item['asset']} {item['location']} :: {item['claim'][:50]}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
