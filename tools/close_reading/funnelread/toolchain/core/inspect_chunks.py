#!/usr/bin/env python3
"""Inspect chunk boundaries and chapter shape for OCR/parsing defects."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import discover_sources  # noqa: E402

END_PUNCTUATION = set("。！？!?；;：:，,、.）)]》」』”’\"'")
START_CONTINUATION = set("，,。！？；：）)]》」』”’")

ATTRIBUTION = re.compile(r"——[\u4e00-\u9fff·A-Za-z]{2,14}$")
# 领域启发式（换书需复核）：版权页线索词，中文图书通用度较高。
COLOPHON = ("版权所有", "侵权必究", "责任编辑", "封面设计", "ISBN")
# 领域启发式（换书需复核）：图表说明线索词。"点历史/指数/亿元"来自投资类图书，
# 换到别的领域需复核；只影响"末字非句读"块的分类计数，不改正文、不改硬门禁。
CHART_HINT = re.compile(r"图\s?\d|资料来源|亿元|%|点历史|指数")


def classify_end(text: str) -> str:
    """Label a non-punctuated chunk ending so the count stays actionable.

    A chunk ending without punctuation is not automatically a defect: quote
    attributions ("——彼得·林奇"), headings, colophon lines and chart captions
    all end that way by design.
    """
    tail = text.rstrip()
    if ATTRIBUTION.search(tail):
        return "quote_attribution"
    if any(marker in tail for marker in COLOPHON):
        return "colophon"
    if CHART_HINT.search(tail):
        return "chart_caption"
    last_line = tail.splitlines()[-1].strip() if tail.splitlines() else tail
    if len(last_line) < 18 or len(tail) < 40:
        return "heading"
    return "suspicious"


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    items = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                items.append(json.loads(line))
    return items


def inspect(extracted: Path) -> Dict[str, Any]:
    parents = read_jsonl(extracted / "parents.jsonl") if (extracted / "parents.jsonl").is_file() else []
    children = read_jsonl(extracted / "children.jsonl") if (extracted / "children.jsonl").is_file() else []
    parent_bad_end = [
        {"chunk_id": item.get("chunk_id"), "tail": item.get("text", "")[-24:], "class": classify_end(item.get("text", ""))}
        for item in parents
        if item.get("text") and item["text"].rstrip()[-1] not in END_PUNCTUATION
    ]
    end_classes: Dict[str, int] = {}
    for entry in parent_bad_end:
        end_classes[entry["class"]] = end_classes.get(entry["class"], 0) + 1
    child_bad_end = [
        {"chunk_id": item.get("chunk_id"), "tail": item.get("text", "")[-24:]}
        for item in children
        if item.get("text") and item["text"].rstrip()[-1] not in END_PUNCTUATION
    ]
    child_bad_start = [
        {"chunk_id": item.get("chunk_id"), "head": item.get("text", "")[:24]}
        for item in children
        if item.get("text") and item["text"].lstrip()[:1] in START_CONTINUATION
    ]
    chapter_lengths: Dict[str, int] = {}
    for item in parents:
        chapter_id = item.get("chapter_id", "")
        chapter_lengths[chapter_id] = chapter_lengths.get(chapter_id, 0) + item.get("char_count", 0)
    short_chapters = [{"chapter_id": k, "char_count": v} for k, v in chapter_lengths.items() if v < 80]
    missing_section_path = [
        item.get("chunk_id") for item in parents + children if not item.get("section_path")
    ]
    mismatch_section_path = [
        {"chunk_id": item.get("chunk_id"), "path_tail": (item.get("section_path") or [""])[-1], "chapter_title": item.get("chapter_title")}
        for item in parents + children
        if item.get("section_path") and item["section_path"][-1] != item.get("chapter_title")
    ]
    return {
        "source_id": json.loads((extracted / "manifest.json").read_text(encoding="utf-8")).get("source_id"),
        "parent_count": len(parents),
        "child_count": len(children),
        "parent_bad_end_count": len(parent_bad_end),
        "parent_bad_end_classes": end_classes,
        "parent_bad_end_suspicious": end_classes.get("suspicious", 0),
        "child_bad_end_count": len(child_bad_end),
        "child_bad_start_count": len(child_bad_start),
        "short_chapter_count": len(short_chapters),
        "missing_section_path_count": len(missing_section_path),
        "section_path_mismatch_count": len(mismatch_section_path),
        "samples": {
            "parent_bad_end": parent_bad_end[:8],
            "child_bad_end": child_bad_end[:8],
            "child_bad_start": child_bad_start[:8],
            "short_chapters": short_chapters[:12],
            "missing_section_path": missing_section_path[:8],
            "section_path_mismatch": mismatch_section_path[:8],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    report = {
        "definition": {
            "parent_bad_end": "父块末字不是句读标点，可能是长段落硬切",
            "child_bad_start": "子块首字是续句标点，可能从句中开始",
            "short_chapter": "父块累计字符不足 80，可能是空章或标题误判",
            "missing_section_path": "块缺少标题层级路径，引用只能显示章号，读者无法定位到部/节",
        },
        "sources": [inspect(path) for path in discover_sources(args.results_dir).values()],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for source in report["sources"]:
        print(
            f"{source['source_id']}: parent_bad_end={source['parent_bad_end_count']} "
            f"(suspicious={source['parent_bad_end_suspicious']}) "
            f"child_bad_start={source['child_bad_start_count']} short_chapters={source['short_chapter_count']} "
            f"missing_section_path={source['missing_section_path_count']}"
        )
    print(f"-> {args.output}")
    missing = sum(source["missing_section_path_count"] for source in report["sources"])
    if missing:
        print(f"FAIL: {missing} 个块缺少 section_path，先运行 scripts/core/enrich_section_path.py")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
