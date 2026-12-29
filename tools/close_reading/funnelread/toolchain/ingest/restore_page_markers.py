#!/usr/bin/env python3
"""把页标记补回已清洗、已修正的正文层（不改一个字）。

为什么需要它：`content.structured.md` 经过多轮修正后可能只剩正文、没有
`<!-- Page N -->`。此时 `prepare_book.py` 拿不到任何页号，章节与段落的
`pages` 全为空——而 `quality.json` 的 `chapters_without_pages` 又是空数组
（"全书都没有页号"曾被当成"没有缺页号的章节"）。页号一丢，`Sxxx#p.N`
引用与"回原页核对"就都失去了依据。

做法：以带页标记的参考层（通常是重新清洗的 `content.raw.md`）为坐标，
把当前正文层的每段按顺序对齐到参考层，只在段落之间插入原本缺失的
`<!-- Page N -->`，正文一个字符都不动。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.blocks import PAGE_MARKER_RE  # noqa: E402  页标记语法与主流程同源
from lib.reports import write_json  # noqa: E402


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


def page_boundaries(reference: str) -> Tuple[str, List[Tuple[int, int]]]:
    """把参考层压成"去空白字符串 + 每页起始偏移"，偏移与字符串同一坐标系。"""
    chars: List[str] = []
    boundaries: List[Tuple[int, int]] = []
    position = 0  # 归一化字符串里的字符偏移，不是行数
    for raw in reference.split("\n"):
        stripped = raw.strip()
        marker = PAGE_MARKER_RE.match(stripped)
        if marker:
            boundaries.append((position, int(marker.group("page"))))
            continue
        if stripped.startswith("<!--"):
            continue
        piece = _norm(raw)
        chars.append(piece)
        position += len(piece)
    return "".join(chars), boundaries


def reference_page_lengths(reference: str) -> Dict[int, int]:
    """参考层每页的正文长度（归一化字符），用于识别"有正文却没插上标记"的页。"""
    lengths: Dict[int, int] = {}
    current = None
    for raw in reference.split("\n"):
        stripped = raw.strip()
        marker = PAGE_MARKER_RE.match(stripped)
        if marker:
            current = int(marker.group("page"))
            lengths.setdefault(current, 0)
            continue
        if stripped.startswith("<!--") or current is None:
            continue
        lengths[current] = lengths.get(current, 0) + len(_norm(raw))
    return lengths


def page_at(offset: int, boundaries: List[Tuple[int, int]]) -> int:
    page = boundaries[0][1] if boundaries else 0
    for position, number in boundaries:
        if position <= offset:
            page = number
        else:
            break
    return page


def _paragraphs(lines: List[str]) -> List[Tuple[int, int, str]]:
    result: List[Tuple[int, int, str]] = []
    index = 0
    while index < len(lines):
        if not lines[index].strip():
            index += 1
            continue
        start = index
        while index < len(lines) and lines[index].strip():
            index += 1
        result.append((start, index, _norm("".join(lines[start:index]))))
    return result


def insert_markers(target: str, reference: str) -> Tuple[str, Dict[str, object]]:
    ref_norm, boundaries = page_boundaries(reference)
    if not boundaries:
        raise SystemExit("参考层没有任何 `<!-- Page N -->` 标记，无法作为页号坐标。")

    lines = target.split("\n")
    paragraphs = _paragraphs(lines)

    cursor = 0
    misses = 0
    assignments: List[Dict[str, object]] = []
    for ordinal, (start, end, text) in enumerate(paragraphs, 1):
        matched_at = -1
        for length in (24, 16, 10, 6):
            if len(text) < length:
                continue
            position = ref_norm.find(text[:length], cursor)
            if position >= 0:
                matched_at = position
                break
        if matched_at < 0:
            misses += 1
            position = cursor
        else:
            cursor = matched_at + 1
        assignments.append({"paragraph": ordinal, "page": page_at(position, boundaries), "matched": matched_at >= 0, "start": start})

    page_by_start = {item["start"]: item["page"] for item in assignments}
    output: List[str] = []
    current_page = None
    inserted = 0
    index = 0
    while index < len(lines):
        if not lines[index].strip():
            output.append(lines[index])
            index += 1
            continue
        page = page_by_start.get(index)
        if page is not None and page != current_page:
            output.append(f"<!-- Page {page} -->")
            current_page = page
            inserted += 1
        while index < len(lines) and lines[index].strip():
            output.append(lines[index])
            index += 1

    counts: Dict[str, int] = {}
    for item in assignments:
        key = str(item["page"])
        counts[key] = counts.get(key, 0) + 1

    body_lengths = reference_page_lengths(reference)
    marked_pages = {item["page"] for item in assignments}
    missing = sorted(page for page, length in body_lengths.items() if length >= 20 and page not in marked_pages)

    report: Dict[str, object] = {
        "paragraphs": len(paragraphs),
        "pages_in_reference": len(boundaries),
        "first_page": boundaries[0][1],
        "last_page": boundaries[-1][1],
        "unmatched_paragraphs": misses,
        "markers_inserted": inserted,
        "pages_covered": len(counts),
        "missing_pages": missing,
        "paragraphs_per_page": counts,
    }
    return "\n".join(output).rstrip("\n") + "\n", report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="缺页标记的正文层（content.structured.md）")
    parser.add_argument("--reference", type=Path, required=True, help="带 `<!-- Page N -->` 的参考层")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, help="对齐报告 JSON")
    args = parser.parse_args()

    text, report = insert_markers(
        args.target.read_text(encoding="utf-8"),
        args.reference.read_text(encoding="utf-8"),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    if args.report:
        write_json(args.report, report)
    print(
        f"段落 {report['paragraphs']}，插入 {report['markers_inserted']} 个页标记，"
        f"覆盖 {report['pages_covered']} 页，未匹配段 {report['unmatched_paragraphs']}，"
        f"有正文但未标记的页 {len(report['missing_pages'])} -> {args.output}"
    )
    if report["missing_pages"]:
        print(f"  未标记页：{report['missing_pages'][:20]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
