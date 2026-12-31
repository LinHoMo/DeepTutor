"""给已存在的 parents/children 补 `section_path`（标题层级路径），不重建分块。

为什么不直接重建：重建会重新切块，`chunk_id` 与 `source_refs` 都可能变，
已交付资产里的引用会跟着漂。本脚本只加字段，id 一个不动。

用法：
    python scripts/core/enrich_section_path.py --results-dir project/investing            # 默认 dry-run
    python scripts/core/enrich_section_path.py --results-dir project/investing --apply    # 真正写盘

幂等：已经有正确 section_path 的块不会被改写；缺失或不一致才更新。
**默认 dry-run**：只统计会改多少块，必须显式 `--apply` 才写；写前把原文件
完整副本留在 <source-dir>/_backup/section-path-<UTC>/，再原子替换。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import atomic_write_text  # noqa: E402
from lib.reports import write_json  # noqa: E402
from lib.sections import as_text, path_by_chapter  # noqa: E402
from lib.source_registry import discover_sources  # noqa: E402


def read_jsonl(path: Path) -> List[Dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: Sequence[Dict]) -> None:
    atomic_write_text(path, "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows))


def enrich_source(directory: Path, apply: bool) -> Dict:
    content = directory / "content.md"
    result = {"directory": directory.name, "ok": False, "problems": [], "updated": 0, "unchanged": 0}
    if not content.exists():
        result["problems"].append("缺少 content.md，无法确定标题层级")
        return result

    paths = path_by_chapter(content.read_text(encoding="utf-8"))
    if not paths:
        result["problems"].append("content.md 里没有章节标记，标题层级为空")
        return result

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = directory / "_backup" / f"section-path-{stamp}"

    for name in ("parents.jsonl", "children.jsonl"):
        path = directory / name
        if not path.exists():
            continue
        rows = read_jsonl(path)
        missing_chapters: List[str] = []
        file_touched = False
        for row in rows:
            chapter_id = row.get("chapter_id", "")
            expected = paths.get(chapter_id)
            if not expected:
                missing_chapters.append(chapter_id)
                continue
            if row.get("section_path") == expected and row.get("section_path_text") == as_text(expected):
                result["unchanged"] += 1
                continue
            row["section_path"] = list(expected)
            row["section_path_text"] = as_text(expected)
            result["updated"] += 1
            file_touched = True
        if missing_chapters:
            result["problems"].append(f"{name}: {len(missing_chapters)} 个块找不到章节标题链")
        if file_touched and apply:
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup / name)
            write_jsonl(path, rows)

    result["ok"] = not result["problems"]
    if result["updated"] and apply:
        result["backup"] = str(backup)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="补 section_path（默认 dry-run，--apply 才写）")
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="报告输出路径")
    parser.add_argument("--apply", action="store_true", help="真正写盘（默认只统计，不写文件）")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写文件（默认行为，保留兼容）")
    args = parser.parse_args(argv)
    if args.apply and args.dry_run:
        print("拒绝执行：--apply 与 --dry-run 互斥。", file=sys.stderr)
        return 2

    sources = [enrich_source(path, apply=bool(args.apply)) for path in discover_sources(args.results_dir).values()]
    report = {
        "method": "按 content.md 的章节标记与标题级别派生标题链；只加字段，不动 chunk_id",
        "mode": "apply" if args.apply else "dry-run",
        "dry_run": not args.apply,
        "sources": sources,
    }
    if args.output:
        write_json(args.output, report)

    for item in sources:
        state = "ok" if item["ok"] else "FAIL " + "; ".join(item["problems"])
        print(f"{item['directory']}: updated={item['updated']} unchanged={item['unchanged']} {state}")
    print(f"mode={report['mode']}" + ("（未写盘；确认后加 --apply）" if not args.apply else "（已写盘，原文件在 _backup/）"))
    return 0 if all(item["ok"] for item in sources) else 1


if __name__ == "__main__":
    raise SystemExit(main())
