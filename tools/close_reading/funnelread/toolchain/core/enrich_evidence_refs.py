#!/usr/bin/env python3
"""为已有证据补多段锚点（不新造引用）。

**不得用于让低分证据过门禁。** 门禁（`verify_evidence.py`）按 claim 全部引用的
并集打分；如果这里用比门禁更低的阈值往 claim 里塞"沾一点边"的段落，就能把
低分证据刷成合格，属于规避证据门禁。因此：

- 阈值默认等于门禁阈值（`lib.asset_metrics.EVIDENCE_LOW_OVERLAP_THRESHOLD`），
  传低于它的值直接拒绝执行；
- **默认 dry-run**：只输出会改动哪些 claim 的 diff 摘要，必须 `--apply` 才写；
- 写前把原资产备份到 `<asset>.bak`（已存在则追加 UTC 时间戳），再原子替换；
- 候选只来自同一本书、相邻 ±2 章的真实段落，且必须已在正文层存在。

注意：这里用的是**未加权** 2-gram 覆盖率，门禁用的是 IDF 加权覆盖率；两者口径
不同，本脚本只能补"确实相关但漏引"的锚点，补完仍须重跑门禁复核。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import (  # noqa: E402
    EVIDENCE_LOW_OVERLAP_THRESHOLD,
    asset_files,
    tokenize,
    write_json_with_backup,
)
from lib.source_registry import discover_sources  # noqa: E402
from core.verify_evidence import iter_claims, load_paragraphs  # noqa: E402

REF_RE = re.compile(r"^(S\d{3})#C(\d{3})-P(\d{4})$")
MAX_ADDITIONS = 3
MAX_CHAPTER_DISTANCE = 2


def load_content_map(results_dir: Path) -> Dict[str, Dict[str, str]]:
    content_map: Dict[str, Dict[str, str]] = {}
    for source_id, directory in discover_sources(results_dir).items():
        content = directory / "content.md"
        if content.is_file():
            paragraphs, _ = load_paragraphs(content)
            content_map[source_id] = paragraphs
    return content_map


def plan_claim(claim: Dict[str, Any], location: str, content_map: Dict[str, Dict[str, str]], threshold: float) -> Optional[Dict[str, Any]]:
    """算出这条 claim 会补哪些锚点；不改动入参。"""
    refs = claim.get("source_refs") or []
    if len(refs) != 1:
        return None
    match = REF_RE.match(refs[0])
    if not match:
        return None
    sid, chapter, _ = match.groups()
    paragraphs = content_map.get(sid, {})
    claim_tokens = tokenize(str(claim.get("claim", "")))
    if not claim_tokens:
        return None
    baseline = paragraphs.get(refs[0], "")
    baseline_overlap = len(claim_tokens & tokenize(baseline)) / len(claim_tokens)
    if baseline_overlap >= threshold:
        return None
    candidates: List[Tuple[float, str]] = []
    for ref, text in paragraphs.items():
        ref_match = REF_RE.match(ref)
        if not ref_match or ref_match.group(1) != sid:
            continue
        distance = abs(int(ref_match.group(2)) - int(chapter))
        if distance > MAX_CHAPTER_DISTANCE:
            continue
        score = len(claim_tokens & tokenize(text)) / len(claim_tokens)
        if score >= threshold:
            candidates.append((score - min(distance, MAX_CHAPTER_DISTANCE) * 0.01, ref))
    candidates.sort(reverse=True)
    additions = [ref for _, ref in candidates[:MAX_ADDITIONS] if ref not in refs]
    if not additions:
        return None
    return {
        "location": location,
        "claim": str(claim.get("claim", ""))[:80],
        "before": list(refs),
        "additions": additions,
        "after": list(refs) + additions,
        "baseline_overlap": round(baseline_overlap, 4),
        "best_candidate_overlap": round(candidates[0][0], 4) if candidates else 0.0,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument(
        "--threshold",
        type=float,
        default=EVIDENCE_LOW_OVERLAP_THRESHOLD,
        help=f"候选段落的最低重叠率；不得低于门禁阈值 {EVIDENCE_LOW_OVERLAP_THRESHOLD}",
    )
    parser.add_argument("--apply", action="store_true", help="真正写盘（默认 dry-run，只出 diff 摘要）")
    parser.add_argument("--dry-run", action="store_true", help="显式 dry-run（默认行为，保留兼容）")
    parser.add_argument("--output", type=Path, default=None, help="把计划/结果写成 JSON 报告")
    args = parser.parse_args(argv)

    if args.threshold < EVIDENCE_LOW_OVERLAP_THRESHOLD:
        print(
            f"拒绝执行：--threshold={args.threshold} 低于证据门禁阈值 {EVIDENCE_LOW_OVERLAP_THRESHOLD}；"
            "用更低阈值补引用会让低分证据绕过门禁。",
            file=sys.stderr,
        )
        return 2
    if args.apply and args.dry_run:
        print("拒绝执行：--apply 与 --dry-run 互斥。", file=sys.stderr)
        return 2
    if not args.results_dir.is_dir():
        print(f"结果目录不存在：{args.results_dir}", file=sys.stderr)
        return 2

    apply = bool(args.apply)
    content_map = load_content_map(args.results_dir)
    files: List[Dict[str, Any]] = []
    changed_files = changed_items = written_files = 0
    for path in asset_files(args.results_dir):
        data = json.loads(path.read_text(encoding="utf-8"))
        plans = []
        for location, claim in list(iter_claims(data)):
            plan = plan_claim(claim, location, content_map, args.threshold)
            if not plan:
                continue
            plans.append(plan)
            if apply:
                # iter_claims 产出的是资产里的原对象，直接改它即可，无需按路径回找。
                claim["source_refs"] = plan["after"]
        entry: Dict[str, Any] = {"file": str(path), "changes": plans, "written": False}
        if plans:
            changed_files += 1
            changed_items += len(plans)
            if apply:
                entry["backup"] = str(write_json_with_backup(path, data))
                entry["written"] = True
                written_files += 1
        files.append(entry)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "apply" if apply else "dry-run",
        "threshold": args.threshold,
        "gate_threshold": EVIDENCE_LOW_OVERLAP_THRESHOLD,
        "method": "同书相邻 ±2 章的真实段落，未加权 2-gram 覆盖率 ≥ 阈值才补；最多 3 个锚点",
        "caveat": "不得用于让低分证据过门禁；补完必须重跑 verify_evidence.py 复核。",
        "files": files,
        "summary": {"files": changed_files, "items": changed_items, "written_files": written_files},
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for entry in files:
        if not entry["changes"]:
            continue
        state = "written" if entry["written"] else "would change"
        print(f"{Path(entry['file']).name}: {state} {len(entry['changes'])} claim(s)")
        for plan in entry["changes"]:
            print(
                f"  ~ {plan['location']} overlap={plan['baseline_overlap']} "
                f"+{','.join(plan['additions'])}"
            )
    print(f"files={changed_files} items={changed_items} mode={report['mode']}")
    if not apply:
        print("dry-run：未写任何资产；确认 diff 后加 --apply 才写（写前自动备份 .bak）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
