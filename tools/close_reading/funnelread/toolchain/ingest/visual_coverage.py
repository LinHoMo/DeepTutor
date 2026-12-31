"""视觉复核覆盖报告：把复核队列与观察记录对齐，并披露覆盖率。

用法：
    python scripts/ingest/visual_coverage.py --queue quality/visual-review-queue.json \
        --record quality/visual-review-record.json --total-pages 259 \
        --output quality/visual-coverage.json

设计约束：
- 覆盖率永远按"已渲染并观察的页"计算，不按"队列已列出"计算；
- 只要 reviewed < total_pages，state 就是 partial，并写进 note，不允许静默；
- 队列条目如果出现在观察记录里，状态从 pending 改为 reviewed（以记录为准）；
- 高优先级条目仍 pending 时退出码 2，交给 run_checks 判失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def reconcile(queue: Dict[str, Any], record: Dict[str, Any]) -> Dict[str, Any]:
    """按观察记录回写队列状态，返回 {page: status}。"""
    observed = {}
    for item in record.get("observations", []):
        page = item.get("page")
        if isinstance(page, int):
            observed[page] = item.get("status", "reviewed")
    for entry in queue.get("included", []):
        page = entry.get("page")
        if page in observed:
            entry["status"] = "reviewed"
            entry["observation_status"] = observed[page]
        elif entry.get("status") not in {"reviewed", "skipped"}:
            entry["status"] = "pending"
    return observed


def summarize(
    queue: Dict[str, Any],
    record: Dict[str, Any],
    total_pages: Optional[int],
) -> Dict[str, Any]:
    observed = reconcile(queue, record)
    rendered = sorted({p for p in record.get("rendered_pages", []) if isinstance(p, int)})
    reviewed = sorted(observed)
    pending = [e for e in queue.get("included", []) if e.get("status") == "pending"]
    pending_high = [e.get("page") for e in pending if e.get("priority") == "高"]
    unreviewed_pages = None
    if total_pages:
        unreviewed_pages = max(total_pages - len(reviewed), 0)
    state = "complete" if total_pages and len(reviewed) >= total_pages else "partial"
    ratio = round(len(reviewed) / total_pages, 4) if total_pages else None

    note = (
        f"已对 {len(reviewed)}/{total_pages or '未知'} 页做视觉观察（渲染 {len(rendered)} 页），"
        f"覆盖率 {ratio if ratio is not None else '未知'}；正文其余页未逐页视觉复核，属于部分覆盖，"
        "不代表这些页的文本层已被验证。"
    )
    return {
        "schema_version": "1.0",
        "source_ids": queue.get("source_ids", []),
        "method": "queue + observation record 对齐；覆盖率按已观察页计",
        "state": state,
        "total_pages": total_pages,
        "pages_rendered": len(rendered),
        "pages_reviewed": len(reviewed),
        "coverage_ratio": ratio,
        "unreviewed_pages": unreviewed_pages,
        "pending_total": len(pending),
        "pending_high": pending_high,
        "reviewed_pages": reviewed,
        "unreviewed_queue_pages": sorted(e.get("page") for e in pending),
        "note": note,
        "queue": queue,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="视觉复核覆盖报告")
    parser.add_argument("--queue", required=True, help="visual-review-queue.json")
    parser.add_argument("--record", required=True, help="visual-review-record.json")
    parser.add_argument("--total-pages", type=int, default=None, help="原书总页数；缺省则不判覆盖率")
    parser.add_argument("--output", required=True, help="覆盖报告输出路径（同时回写队列状态）")
    parser.add_argument("--max-pending-high", type=int, default=0, help="允许的高优先级未复核页数")
    args = parser.parse_args(argv)

    queue_path = Path(args.queue)
    record_path = Path(args.record)
    queue = load_json(queue_path)
    record = load_json(record_path)
    report = summarize(queue, record, args.total_pages)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    queue_path.write_text(
        json.dumps(report["queue"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    print(
        f"visual coverage: {report['pages_reviewed']}/{report['total_pages']} "
        f"state={report['state']} pending_high={len(report['pending_high'])} -> {out}"
    )
    if len(report["pending_high"]) > args.max_pending_high:
        print(f"未复核的高优先级页：{report['pending_high']}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
