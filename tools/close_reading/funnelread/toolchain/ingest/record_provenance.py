#!/usr/bin/env python3
"""Record honest provenance for an extraction layer that cannot be replayed.

S002 的正文层由模型逐页读图产生，当时没有记录模型名、DPI 与提示词。既成事实
不能靠猜补齐——本脚本只做三件事：

1. 把**已知**字段写全（backend/tool/页数/源文件哈希/冻结时间）；
2. 把**未知**字段显式置空，并列进 ``missing_fields``，说明"这一层不能原样重跑"；
3. 把评测证据（``quality/engine-benchmark.json``）挂到 ``benchmark``，说明"换引擎
   会得到什么结果、为什么没有换"。

产出写入 ``manifest.json.extraction`` 与 ``extract.json``，幂等。

用法：
    python scripts/ingest/record_provenance.py --book-dir project/investing/extracted/pdf-li-daxiao \
        --results-dir project/investing
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional


def sha256(path: Path) -> str:
    """唯一实现：lib.asset_metrics -> funnelread.core.store（大写、流式）。"""
    import sys
    for _parent in Path(__file__).resolve().parents:
        if (_parent / "lib" / "asset_metrics.py").is_file():
            if str(_parent) not in sys.path:
                sys.path.insert(0, str(_parent))
            break
    from lib.asset_metrics import sha256_file
    return sha256_file(path)

def book_manifest(book_dir: Path) -> Optional[Path]:
    for name in ("manifest.json",):
        path = book_dir / name
        if path.is_file():
            return path
    return None


def build_record(manifest: Dict, extract: Dict, results_dir: Path) -> Dict:
    existing = dict(manifest.get("extraction") or {})
    known = {
        "backend": existing.get("backend") or extract.get("backend") or "unknown",
        "tool": existing.get("tool") or extract.get("tool") or "（未记录）",
        "total_pages": manifest.get("source_pages") or extract.get("total_pages"),
        "source_sha256": manifest.get("source_sha256"),
        "page_scope": extract.get("scope"),
    }
    missing = []
    for field, label in (
        ("model_identifier", "模型名与版本"),
        ("dpi", "渲染 DPI"),
        ("prompt", "转录提示词"),
        ("per_page_timestamps", "逐页时间戳"),
    ):
        if not existing.get(field):
            missing.append(label)
    benchmark = results_dir / "quality" / "ingestion-benchmark" / "engine-benchmark.json"
    record: Dict = {
        "provenance_version": "1.1",
        "backend": known["backend"],
        "tool": known["tool"],
        "total_pages": known["total_pages"],
        "page_scope": known["page_scope"],
        "source_sha256": known["source_sha256"],
        "model_identifier": existing.get("model_identifier"),
        "dpi": existing.get("dpi"),
        "prompt": existing.get("prompt"),
        "per_page_timestamps": existing.get("per_page_timestamps"),
        "missing_fields": missing,
        "reproducible": bool(existing.get("model_identifier") and existing.get("prompt")),
        "frozen_at": existing.get("frozen_at") or datetime.now(timezone.utc).isoformat(),
        "note": (
            "该层由模型逐页读图转录，运行时的模型名/DPI/提示词未落盘；"
            "因此只能审计、不能原样重跑。页级真值与换引擎对照见 benchmark。"
        ),
    }
    if benchmark.is_file():
        data = json.loads(benchmark.read_text(encoding="utf-8"))
        engines = {item["engine"]: item for item in data.get("engines", [])}
        record["benchmark"] = {
            "file": "quality/ingestion-benchmark/engine-benchmark.json",
            "pages": data.get("pages"),
            "docling_mean_cer": (engines.get("docling") or {}).get("mean_cer"),
            "vision_mean_cer": (engines.get("vision_raw") or {}).get("mean_cer"),
            "decision": (data.get("decision") or ""),
        }
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book-dir", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    manifest_path = book_manifest(args.book_dir)
    if manifest_path is None:
        raise SystemExit(f"找不到 manifest.json：{args.book_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    extract_path = args.book_dir / "extract.json"
    extract = json.loads(extract_path.read_text(encoding="utf-8")) if extract_path.is_file() else {}
    record = build_record(manifest, extract, args.results_dir)

    if args.dry_run:
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0
    manifest["extraction"] = record
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if extract_path.is_file():
        extract["provenance"] = record
        extract_path.write_text(json.dumps(extract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"provenance -> {manifest_path} (reproducible={record['reproducible']}, missing={len(record['missing_fields'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
