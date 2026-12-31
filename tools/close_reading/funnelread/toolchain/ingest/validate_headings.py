#!/usr/bin/env python3
"""Trace every manually supplied known heading back to the OCR source."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ingest.clean_ocr_markdown import normalize_heading  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headings", type=Path, required=True)
    parser.add_argument("--raw-markdown", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    raw = args.raw_markdown.read_text(encoding="utf-8")
    raw_normalized = normalize_heading(raw)
    raw_loose = re.sub(r"[-—–一一]", "", raw_normalized)
    results: List[Dict[str, str]] = []
    for line in args.headings.read_text(encoding="utf-8").splitlines():
        heading = line.strip()
        if not heading:
            continue
        key = normalize_heading(heading)
        loose_key = re.sub(r"[-—–一一]", "", key)
        if key and key in raw_normalized:
            status = "matched"
        elif loose_key and loose_key in raw_loose:
            status = "manual_correction"
        else:
            status = "unmatched"
        results.append({"heading": heading, "normalized": key, "status": status})

    matched = sum(1 for item in results if item["status"] == "matched")
    corrected = sum(1 for item in results if item["status"] == "manual_correction")
    report = {
        "headings_file": args.headings.name,
        "raw_markdown": args.raw_markdown.name,
        "provenance_note": "matched 表示标题出现在 OCR 原文；manual_correction 表示仅在忽略破折号变体后匹配，属于人工修正，需与扫描件核对。",
        "summary": {
            "total": len(results),
            "matched": matched,
            "manual_corrections": corrected,
            "unmatched": len(results) - matched - corrected,
            "match_rate": round((matched + corrected) / len(results), 4) if results else 0,
        },
        "items": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"total={len(results)} matched={matched} corrections={corrected} unmatched={report['summary']['unmatched']} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
