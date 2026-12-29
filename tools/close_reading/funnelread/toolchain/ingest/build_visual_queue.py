#!/usr/bin/env python3
"""Build a visual-review queue from parsing and quality anomalies.

Works for any scanned source under results_dir. Book-specific facts (front
matter pages, source id) are optional CLI inputs or are inferred from the
pipeline's own outputs, never hardcoded.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import discover_sources  # noqa: E402


def parse_pages(value: Optional[str]) -> List[int]:
    pages: List[int] = []
    for part in (value or "").split(","):
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            pages.append(int(part))
    return pages


def first_content_page(content_path: Path) -> Optional[int]:
    if not content_path.is_file():
        return None
    match = re.search(r"<!--\s*pages?:\s*(\d+)", content_path.read_text(encoding="utf-8"))
    return int(match.group(1)) if match else None


def raw_page_texts(raw_path: Path) -> Dict[int, str]:
    if not raw_path.is_file():
        return {}
    chunks = re.split(r"(?=<!--\s*Page\s+\d+\s*-->)", raw_path.read_text(encoding="utf-8"))
    result: Dict[int, str] = {}
    for part in chunks:
        match = re.match(r"<!--\s*Page\s+(\d+)\s*-->", part)
        if match:
            result[int(match.group(1))] = part
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--source-id", help="只处理指定来源；默认处理全部含原页 OCR 的来源")
    parser.add_argument("--front-matter-pages", help="显式指定前置页，如 5,6,18；默认从正文起始页自动推断")
    args = parser.parse_args()

    entries: Dict[int, Dict] = {}

    def add(page: int, reason: str, priority: str, refs: Optional[List[str]] = None) -> None:
        if page < 1:
            return
        item = entries.setdefault(
            page,
            {"page": page, "reasons": [], "priority": priority, "text_refs": [], "status": "pending"},
        )
        if reason not in item["reasons"]:
            item["reasons"].append(reason)
        for ref in refs or []:
            if ref not in item["text_refs"]:
                item["text_refs"].append(ref)
        if priority == "高":
            item["priority"] = "高"

    explicit_front = parse_pages(args.front_matter_pages)
    chunk_report_path = args.results_dir / "quality/chunk-inspection.json"
    chunk_report = json.loads(chunk_report_path.read_text(encoding="utf-8")) if chunk_report_path.is_file() else {"sources": []}
    bad_by_source: Dict[str, set[str]] = {}
    for source in chunk_report.get("sources", []):
        sid = source.get("source_id")
        if not sid:
            continue
        bad_by_source[sid] = {
            sample["chunk_id"] for sample in source.get("samples", {}).get("parent_bad_end", [])
        }

    sources = discover_sources(args.results_dir)
    if args.source_id:
        sources = {k: v for k, v in sources.items() if k == args.source_id}
    if not sources:
        raise SystemExit("未发现任何 extracted/*/manifest.json；无法生成视觉复核队列。")

    for source_id, extracted in sources.items():
        raw_pages = raw_page_texts(extracted / "content.raw.md")
        if not raw_pages:
            continue
        for page, part in raw_pages.items():
            if "Image omitted" in part:
                add(page, "OCR 报告有图片未导出", "高", [])

        first_page = first_content_page(extracted / "content.md")
        front_pages = explicit_front or [
            page for page, part in raw_pages.items()
            if first_page and page < first_page and len(re.sub(r"<!--.*?-->", "", part).strip()) > 30
        ]
        for page in front_pages:
            add(page, "前言/目录页，OCR 噪声较多且被标准化流程排除", "中", [])

        parents = extracted / "parents.jsonl"
        if parents.is_file():
            for line in parents.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                if item.get("chunk_id") not in bad_by_source.get(source_id, set()) or not item.get("pages"):
                    continue
                page = int(item["pages"][0])
                add(page, "父块末字非句读，疑似原文截断或硬切", "中", item.get("source_refs", [])[:3])

    ordered = sorted(entries.values(), key=lambda item: (item["priority"] != "高", item["page"]))
    report = {
        "source_ids": sorted(sources),
        "method": "视觉路径独立于文本解析；队列来自图片缺失、分块异常与前置页排除",
        "note": "视觉复核结果必须写成观察记录，不得直接覆盖文本层；差异进入 quality 报告。",
        "total": len(ordered),
        "included": ordered[: args.limit],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"queued={len(ordered)} included={len(report['included'])} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
