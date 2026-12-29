"""多书整合：从单书资产生成 multi 骨架。

铁律（与 CHARTER 一致）：**只做减法，不新增主张**。
- ``documents[].core_arguments`` 逐字取自单书资产（字段级复制，不改写）；
- 共识只在**多个来源都有**的论点上成立，``independence`` 由来源数反推；
- 分歧不取平均：并列呈现双方立场与前提，分类只区分实质分歧/口径差异。

相似度用确定性 2-gram（与 engine.merge 同一实现），语义确认交给人或执行体。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from funnelread.core.ident import parse_ref
from funnelread.engine.merge import bigrams, jaccard

CONSENSUS_THRESHOLD = 0.30
# 每个来源选多少条论点：书（信息密度低、论点少）多选，文章（密度高）少选。
# 来源越多，每源越少——否则 10 篇文章会产出上百条，对比失去焦点。
MAX_SELECTED_PER_BOOK = 8
MAX_SELECTED_PER_ARTICLE = 5
MAX_TOTAL_ARGUMENTS = 60


def budget_for(count: int) -> int:
    """按来源数量决定每个来源选多少条。"""
    if count <= 2:
        return MAX_SELECTED_PER_BOOK
    if count <= 4:
        return 6
    return min(MAX_SELECTED_PER_ARTICLE, max(3, MAX_TOTAL_ARGUMENTS // max(1, count)))


class MergeError(RuntimeError):
    """多书整合无法生成。"""


def build_multi(assets: Dict[str, Dict], *, title: str = "",
                category: str = "reading") -> Dict:
    """由单书资产构造 multi 资产骨架。

    ``assets``: ``{source_id: asset_dict}``，至少两本。
    """
    if len(assets) < 2:
        raise MergeError(f"多书整合至少需要两个来源，当前 {len(assets)} 个")

    documents = []
    units: List[Dict] = []  # 扁平化论点单元
    budget = budget_for(len(assets))
    for sid, asset in assets.items():
        selected = _select_arguments(asset, budget)
        documents.append({
            "source_id": sid,
            "title": asset.get("metadata", {}).get("title", sid),
            "core_topic": asset.get("core_topic", {}),
            "core_arguments": selected,          # 逐字复制，不加工
            "extraction_status": asset.get("metadata", {}).get("extraction_status", "complete"),
            "scope": (asset.get("metadata", {}).get("reading_contract") or {}).get("scope", "full"),
        })
        for argument in selected:
            units.append({
                "source_id": sid,
                "argument": argument.get("argument", ""),
                "source_refs": list(argument.get("source_refs", [])),
                "argument_id": argument.get("argument_id", ""),
            })

    groups = _cluster(units)
    consensus, divergence = _split(groups)
    missing = []
    if not consensus:
        missing.append(
            f"按字面相似度（阈值 {CONSENSUS_THRESHOLD}）未找到跨书共识论点。"
            "这是诚实结果：两书的表述确实不重叠。共识需要人工判定后补写，"
            "不要用相似度算法伪造。"
        )

    return {
        "schema_version": "1.3",
        "mode": "multi",
        "metadata": {
            "title": title or "多书整合",
            "source_ids": list(assets.keys()),
            "text_type": "mixed",
            "extraction_status": "complete",
            "missing_information": missing,
            "reader_status": "not_tested",
            "derived_from": {
                sid: {
                    "asset_sha256": _sha(asset),
                    "argument_ids": [a.get("argument_id")
                                     for a in _select_arguments(asset, budget_for(len(assets)))],
                    "source_argument_count": len(asset.get("core_arguments", [])),
                }
                for sid, asset in assets.items()
            },
            "selection": {
                "policy": (f"每来源最多选 {budget} 条（{len(assets)} 个来源），"
                           "按引用密度排序"),
                "consensus_threshold": CONSENSUS_THRESHOLD,
            },
        },
        "documents": documents,
        "category_list": _categories(documents),
        "consensus_lib": consensus,
        "divergence_list": divergence,
        "integrated_framework": _framework(documents, title),
        "action_guide": [],
        "ai_usage": {
            "applicable_scenarios": [],
            "prerequisites": [],
            "reasoning_boundaries": ["只做减法：论点逐字来自单书，不新增主张。"],
            "complementary_contexts": [],
        },
        "application_boundary": {
            "assumptions": [],
            "applicable_contexts": [],
            "excluded_contexts": ["个性化实操建议"],
            "source_refs": _all_refs(documents)[:3],
        },
        "limitations": [],
        "interpretations": [],
    }


def _select_arguments(asset: Dict, budget: int = MAX_SELECTED_PER_BOOK) -> List[Dict]:
    """按引用密度选论点（确定性），返回**逐字**副本。"""
    arguments = [a for a in asset.get("core_arguments", []) if a.get("argument")]
    ranked = sorted(
        enumerate(arguments),
        key=lambda pair: (-len(pair[1].get("source_refs") or []), pair[0]),
    )
    chosen = [argument for _i, argument in ranked[:budget]]
    # 保持原始顺序，避免投影顺序随密度抖动
    order = {id(a): i for i, a in enumerate(arguments)}
    chosen.sort(key=lambda a: order[id(a)])
    return [
        {
            "argument_id": a.get("argument_id"),
            "argument": a.get("argument"),
            "evidence": a.get("evidence", []),
            "source_refs": a.get("source_refs", []),
            "statement_type": a.get("statement_type", "原文主张"),
            "confidence": a.get("confidence", "中"),
            "section_path": a.get("section_path", []),
        }
        for a in chosen
    ]


def _cluster(units: List[Dict]) -> List[List[Dict]]:
    """按 2-gram 相似度聚类，同一来源的多条可进同一簇。"""
    groups: List[List[Dict]] = []
    caches = [bigrams(u["argument"]) for u in units]
    for index, unit in enumerate(units):
        placed = False
        for group in groups:
            if jaccard(caches[index], bigrams(group[0]["argument"])) >= CONSENSUS_THRESHOLD:
                group.append(unit)
                placed = True
                break
        if not placed:
            groups.append([unit])
    return groups


def _split(groups: List[List[Dict]]):
    """拆成共识与分歧：跨来源 → 共识；同来源单条 → 不进共识。"""
    consensus, divergence = [], []
    for group in groups:
        sources = {u["source_id"] for u in group}
        if len(sources) >= 2:
            consensus.append({
                "category": "跨书共识",
                "consensus": group[0]["argument"],
                "source_ids": sorted(sources),
                "source_refs": _dedupe([r for u in group for r in u["source_refs"]])[:6],
                "complementary_points": _dedupe(
                    [u["argument"] for u in group[1:] if u["argument"] != group[0]["argument"]]
                )[:4],
                "independence": "独立验证" if len(sources) >= 2 else "单一来源扩展",
                "confidence": "高" if len(sources) >= 2 else "中",
            })
        elif len(group) >= 2:
            # 同书多条相似论点：并列但不宣称共识
            divergence.append({
                "topic": group[0]["argument"][:40],
                "positions": [
                    {"position": u["argument"], "source_ids": [u["source_id"]],
                     "arguments": [u["argument_id"]], "source_refs": u["source_refs"]}
                    for u in group
                ],
                "agreement": "同书内表述差异",
                "context_differences": "同一来源的不同表述，需回原文判断是否同义",
                "evidence_assessment": "未做语义判定，仅按字面相似度聚类",
                "classification": "口径差异",
            })
    return consensus, divergence


def _categories(documents: List[Dict]) -> List[Dict]:
    """按书的主题分类；关系先留空由人补（不臆断）。"""
    return [
        {
            "category": doc["title"],
            "characteristics": (doc.get("core_topic") or {}).get("conclusion", "")[:120],
            "source_ids": [doc["source_id"]],
            "relationships": [],
        }
        for doc in documents
    ]


def _framework(documents: List[Dict], title: str) -> Dict:
    """整合框架：取各书核心问题，不做跨书归纳（那是人的判断）。"""
    return {
        "core_topic": {
            "question": "；".join(
                (doc.get("core_topic") or {}).get("question", "") for doc in documents
            )[:200],
            "conclusion": "见各书结论；跨书结论需人工确认后填写。",
            "source_refs": _all_refs(documents)[:5],
        },
        "logic_framework": [],
        "audience": {"target_readers": [], "problems_solved": []},
    }


def _all_refs(documents: List[Dict]) -> List[str]:
    refs: List[str] = []
    for doc in documents:
        for argument in doc.get("core_arguments", []):
            for ref in argument.get("source_refs", []):
                if ref not in refs:
                    refs.append(ref)
    return refs


def _dedupe(items: List[str]) -> List[str]:
    seen: List[str] = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    return seen


def _sha(asset: Dict) -> str:
    import json

    from funnelread.core.store import sha256_bytes

    return sha256_bytes(json.dumps(asset, ensure_ascii=False, sort_keys=True).encode("utf-8"))
