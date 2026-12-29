#!/usr/bin/env python3
"""Verify that every source reference in FunnelRead assets exists in extracted text.

引用语法、页标记解析与存在性判定的唯一实现都在 `lib/blocks.py`；
本脚本只负责读结果目录、逐资产对账并写报告。这里保留的同名符号只是兼容出口
（`lib/briefs.py`、`export/check_pack.py` 与既有测试仍从本模块 import）。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.blocks import (  # noqa: E402,F401  引用/页标记的唯一定义
    PAGE_REF,
    PARA_REF,
    SECTION_REF,
    build_markers,
    iter_refs,
    ref_exists,
)
from lib.source_registry import asset_files, portable_path, source_content_paths  # noqa: E402
from lib.asset_metrics import iter_documents  # noqa: E402  R6 引文匹配按文档遍历
from lib.citation_match import summarize  # noqa: E402  R6 四态计数


def load_content_map(results_dir: Path) -> Dict[str, Path]:
    """{source_id: content.md}；来源发现统一走 lib.source_registry。"""
    return source_content_paths(results_dir)


QUARANTINE_NAME = "anchor-quarantine.json"


def _judge_asset_citations(
    asset: Dict[str, Any],
    results_dir: Path,
    content_map: Dict[str, Path],
    marker_cache: Dict[str, Tuple[Set[str], Set[str], str]],
) -> List[Dict[str, str]]:
    """对资产里的每条 claim 判引文匹配（R6）。

    核验对象是 **claim + 它的锚点**：论点层的 `argument` 与每条 evidence 的 `claim`
    分别判。``paragraphs`` 从 content.md 现读——与 verify_evidence 同源，
    但这里只做子串包含，不做相似度。
    """
    from lib.blocks import load_paragraphs as _load_paragraphs
    from lib.citation_match import judge_citation

    cache: Dict[str, Tuple[Dict[str, str], Dict[str, List[str]]]] = {}
    for sid, content_path in content_map.items():
        try:
            cache[sid] = _load_paragraphs(content_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache[sid] = ({}, {})

    judgements: List[Dict[str, str]] = []
    for document in iter_documents(asset):
        for argument in document.get("core_arguments") or []:
            refs = [str(r) for r in (argument.get("source_refs") or []) if str(r).strip()]
            stype = argument.get("statement_type")
            text = str(argument.get("argument") or "")
            if refs and text:
                ref = refs[0]
                sid = ref.split("#", 1)[0]
                paragraphs, by_page = cache.get(sid, ({}, {}))
                result = judge_citation(
                    claim=text, ref=ref, statement_type=stype,
                    paragraphs=paragraphs, by_page=by_page,
                )
                judgements.append({
                    **result,
                    "argument_id": str(argument.get("argument_id") or ""),
                    "ref": ref,
                    "level": "argument",
                })
            for evidence in argument.get("evidence") or []:
                ev_refs = [str(r) for r in (evidence.get("source_refs") or []) if str(r).strip()]
                ev_text = str(evidence.get("claim") or "")
                if not ev_refs or not ev_text:
                    continue
                ref = ev_refs[0]
                sid = ref.split("#", 1)[0]
                paragraphs, by_page = cache.get(sid, ({}, {}))
                # evidence 是逐字切片层：一律按逐字核验（不看论点的 statement_type）。
                result = judge_citation(
                    claim=ev_text, ref=ref, statement_type="原文主张",
                    paragraphs=paragraphs, by_page=by_page,
                )
                judgements.append({
                    **result,
                    "argument_id": str(argument.get("argument_id") or ""),
                    "ref": ref,
                    "level": "evidence",
                })
    return judgements


def update_quarantine(quarantine_path: Path, missing: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把本次新发现的缺失锚点追加进隔离区；只增不减，不重复追加。

    隔离区记录"曾经解析失败"的锚点：即使资产修复后缺失清零，历史条目仍然保留
    （dsh-reading 的 quarantine 纪律——解不开的锚点不进渲染，但记录永远留着）。
    返回合并后的完整条目列表。
    """
    existing: List[Dict[str, Any]] = []
    if quarantine_path.is_file():
        try:
            data = json.loads(quarantine_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                existing = [item for item in data.get("quarantined") or [] if isinstance(item, dict)]
        except (OSError, ValueError):
            # 隔离文件损坏时不覆盖历史：保留原样，本次缺失照常写进报告。
            existing = []
    seen = {(str(item.get("asset")), str(item.get("ref"))) for item in existing}
    added: List[Dict[str, Any]] = []
    for item in missing:
        key = (str(item.get("asset")), str(item.get("ref")))
        if key in seen:
            continue
        seen.add(key)
        entry = dict(item)
        entry["first_seen"] = datetime.now(timezone.utc).isoformat()
        entry.setdefault("reason", "ref not found in extracted content at check time")
        existing.append(entry)
        added.append(entry)
    if added or (not quarantine_path.exists() and existing):
        quarantine_path.parent.mkdir(parents=True, exist_ok=True)
        quarantine_path.write_text(
            json.dumps({"quarantined": existing}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return existing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--max-mismatch",
        type=int,
        default=None,
        help=(
            "R6：引文与锚点不匹配（mismatch）条数上限；超过则非零退出。"
            "不传时只出报告——mismatch 是诊断信号，阻断与否由门禁档位决定。"
        ),
    )
    args = parser.parse_args()

    content_map = load_content_map(args.results_dir)
    marker_cache: Dict[str, Tuple[Set[str], Set[str], str]] = {}
    for sid, content_path in content_map.items():
        markers = build_markers(content_path.read_text(encoding="utf-8"))
        for extra in sorted(content_path.parent.glob("content.*.md")):
            extra_markers = build_markers(extra.read_text(encoding="utf-8"))
            markers = (
                markers[0] | extra_markers[0],
                markers[1] | extra_markers[1],
                markers[2] + "\n" + extra_markers[2],
            )
        marker_cache[sid] = markers

    files = asset_files(args.results_dir)
    report = {"generated_for": ".", "content_map": {k: portable_path(v, args.results_dir) for k, v in content_map.items()}, "assets": []}
    total = missing_count = 0
    missing_all: List[Dict[str, Any]] = []
    citation_judgements: List[Dict[str, str]] = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        refs = list(iter_refs(data))
        missing = []
        for location, ref in refs:
            sid = ref.split("#", 1)[0]
            total += 1
            if sid not in marker_cache or not ref_exists(ref, marker_cache[sid]):
                missing.append(
                    {
                        "asset": str(path.relative_to(args.results_dir)).replace("\\", "/"),
                        "location": location,
                        "ref": ref,
                    }
                )
        missing_count += len(missing)
        missing_all.extend(missing)
        # R6：引文与锚点的匹配判定（存在性之外的另一层）。
        judgements = _judge_asset_citations(
            data, args.results_dir, content_map, marker_cache,
        )
        citation_judgements.extend(judgements)
        report["assets"].append(
            {
                "file": str(path.relative_to(args.results_dir)),
                "total_refs": len(refs),
                "missing_refs": missing,
                "citation_match": summarize(judgements),
            }
        )

    report["summary"] = {"total_refs": total, "missing_refs": missing_count, "pass": missing_count == 0}
    counts = summarize(citation_judgements)
    report["summary"].update(
        {
            "verified_refs": counts["verified"],
            "mismatch_refs": counts["mismatch"],
            "unverified_refs": counts["unverified"],
            "not_applicable_refs": counts["not_applicable"],
        }
    )
    report["mismatch_items"] = [j for j in citation_judgements if j["status"] == "mismatch"][:40]
    quarantined = update_quarantine(args.output.parent / QUARANTINE_NAME, missing_all)
    report["quarantine"] = {"path": QUARANTINE_NAME, "total": len(quarantined), "added_this_run": missing_count}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        f"refs={total} missing={missing_count} mismatch={counts['mismatch']} "
        f"verified={counts['verified']} pass={report['summary']['pass']} -> {args.output}"
    )
    if missing_count:
        return 1
    if args.max_mismatch is not None and counts["mismatch"] > args.max_mismatch:
        print(
            f"FAIL: mismatch={counts['mismatch']} > {args.max_mismatch}；"
            "这些引文不在其锚点所指段落里（引错地方），回到原文改锚点或改写主张。"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
