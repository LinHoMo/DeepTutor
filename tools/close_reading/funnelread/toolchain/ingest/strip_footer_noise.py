#!/usr/bin/env python3
"""Strip printed page numbers that OCR glued onto page text.

扫描件的页脚页码会被读进正文末尾，表现为句子断在半句、后面跟着一个三位数：

    "…市场一致向上的力量很容 097"
    <!-- Page 120 -->
    "易把价格推到极高的高度…"

判定要保守：三位数必须落在该页末尾，且与 Page 标记的 PDF 页码存在稳定正偏移
（本书约 18–28，即印刷页码 ≈ PDF 页码 - 22）。正文里的年份、指数点位、金额
不会被误删。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.blocks import split_pages, tail_page  # noqa: E402  页切分与页归属的唯一定义
from lib.reports import write_json  # noqa: E402  报告写入带历史副本

TAIL_NUMBER = re.compile(r"\s(\d{3})\s*$")
OFFSET_MIN = 18
OFFSET_MAX = 28


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="清洗层 Markdown（content.structured.md）")
    parser.add_argument("--output", type=Path, required=True, help="修正清单 JSON")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    text = args.input.read_text(encoding="utf-8")
    segments = split_pages(text)

    changes = []
    rebuilt: List[str] = []
    for index, segment in enumerate(segments):
        page_for_text = tail_page(segments, index)
        stripped_body = segment.body.rstrip()
        match = TAIL_NUMBER.search(stripped_body)
        cleaned = stripped_body
        removed = None
        if match and page_for_text and OFFSET_MIN <= page_for_text - int(match.group(1)) <= OFFSET_MAX:
            removed = match.group(1)
            cleaned = stripped_body[: match.start()].rstrip()
        rebuilt.append(segment.marker + cleaned + segment.body[len(stripped_body):])
        if removed:
            changes.append(
                {
                    "page": page_for_text,
                    "removed": removed,
                    "offset": page_for_text - int(removed),
                    "before": stripped_body[-40:],
                    "after": cleaned[-40:],
                }
            )

    report = {
        "method": "去除 OCR 粘在页面末尾的印刷页码；判定条件为三位数落在页尾且与 Page 标记偏移吻合",
        "target": args.input.name,
        "offset_window": [OFFSET_MIN, OFFSET_MAX],
        "removed_count": len(changes),
        "changes": changes,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, report)
    print(f"removed={len(changes)} -> {args.output}")
    for item in changes:
        print(f"  p{item['page']} -{item['removed']}  …{item['after']}")
    if not args.dry_run and changes:
        args.input.write_text("".join(rebuilt), encoding="utf-8", newline="\n")
        print(f"written -> {args.input}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
