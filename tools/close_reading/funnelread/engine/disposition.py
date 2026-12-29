"""章节处置反推：从资产的实际锚点反推 read_cited，杜绝「标了已读却没有引用」。

0.x 的教训（SKILL.md:80）：``read_cited`` 必须由**资产实际锚点**反推，
不能由计划清单反推。本模块是该规则的实现：处置文件的已读状态
如果与资产引用不一致，以锚点为准生成修正建议。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set

from funnelread.core.contract import ChapterDisposition
from funnelread.core.refs import AnchorIndex, iter_refs


def claim_inventory(briefs: List[dict]) -> Dict[str, int]:
    """统计每章 claim 数：``{chapter_id: claim_count}``。

    ``briefs``: 章节简报列表（``{"chapter_id": ..., "claims": [...]}``）。
    """
    inventory: Dict[str, int] = {}
    for brief in briefs:
        cid = brief.get("chapter_id", "")
        if cid:
            inventory[cid] = len(brief.get("claims", []))
    return inventory


def cited_chapters_from_asset(asset: dict) -> Set[str]:
    """从资产全部引用反推被引用章节集合（不含 section/page 引用）。"""
    chapters = set()
    for _path, ref in iter_refs(asset):
        if "#C" in ref:
            # S001#C003-P0002 / S001#C003-P0002-P0005
            body = ref.split("#", 1)[1]
            chapter = body.split("-P")[0]
            chapters.add(chapter)
    return chapters


def build_disposition(
    asset: dict,
    anchors: AnchorIndex,
    chapters_with_text: Dict[str, int],
    existing: Optional[List[ChapterDisposition]] = None,
) -> List[ChapterDisposition]:
    """生成锚点反推的处置记录。

    规则：
    - 章节有资产引用 → ``read_cited``（锚点是硬证据）；
    - 有简报、有 claim 但无引用 → ``read_background``（要求给出具体理由）；
    - 既无引用也无简报 → 保持 existing 的状态或 ``not_read``，绝不自动标已读。
    """
    cited = cited_chapters_from_asset(asset)
    result: Dict[str, ChapterDisposition] = {}
    if existing:
        for disp in existing:
            result[disp.chapter_id] = disp

    for chapter_id in chapters_with_text:
        if chapter_id in cited:
            result[chapter_id] = ChapterDisposition(
                chapter_id=chapter_id,
                status="read_cited",
                reason="资产锚点反推（有论点引用本章）",
            )
        else:
            current = result.get(chapter_id)
            if current and current.status == "read_cited":
                # 计划说读过、锚点不认——降级并要求人工给出理由
                result[chapter_id] = ChapterDisposition(
                    chapter_id=chapter_id,
                    status="read_background",
                    reason="原有 read_cited 无锚点支撑，反推降级；请补充阅读痕迹说明",
                )
    # 按 chapter_id 排序输出，保证幂等
    return [result[cid] for cid in sorted(result)]


def coverage_stats(
    chapters_with_text: Dict[str, int],
    dispositions: List[ChapterDisposition],
) -> Dict:
    """覆盖率统计（诊断用，不冒充合格线）。"""
    total = len(chapters_with_text)
    by_status: Dict[str, int] = {}
    for disp in dispositions:
        by_status[disp.status] = by_status.get(disp.status, 0) + 1
    read = sum(by_status.get(s, 0) for s in ("read_cited", "read_background", "read_excluded"))
    return {
        "chapters_with_text": total,
        "read_total": read,
        "read_ratio": round(read / total, 3) if total else 0.0,
        "by_status": by_status,
    }
