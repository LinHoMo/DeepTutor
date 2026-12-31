"""跨章合并：把章节简报聚类成全书级论点。

合并语义（SKILL.md 三条硬规则之一）：**只做减法，不新增主张**。
- 相似 claim 聚成一个候选论点，argument 文本必须来自 claim 原句或其严格子集；
- 冲突不取平均：保留双方 claim 与各自的限定条件，交由 reader 复核确认立场；
- 每个候选论点携带全部来源锚点，供内核做存在性与数字校验。

聚类是确定性算法（Jaccard 2-gram 重叠），模型只在 ``review_merge`` 环节
复核聚类结果——这是「智能体解耦」的典型分工：机器做可判定的，模型做语义的。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-zA-Z0-9]+")


def bigrams(text: str) -> Set[str]:
    """中英混合 2-gram：中文按字、英文按词。"""
    tokens = _TOKEN_RE.findall(text)
    grams: Set[str] = set()
    for token in tokens:
        if len(token) < 2:
            grams.add(token)
        else:
            for i in range(len(token) - 1):
                grams.add(token[i : i + 2])
    return grams


def jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class ClaimUnit:
    """简报 claim 的扁平化单元。"""

    text: str
    source_refs: List[str] = field(default_factory=list)
    statement_type: str = "原文主张"
    chapter_id: str = ""
    brief_index: int = 0


@dataclass
class Cluster:
    """一个候选论点：相似 claim 的聚类。"""

    claims: List[ClaimUnit] = field(default_factory=list)

    def argument_text(self) -> str:
        """论点文本 = 首个 claim 原句（不新增主张）。"""
        return self.claims[0].text if self.claims else ""

    def all_refs(self) -> List[str]:
        refs: List[str] = []
        for claim in self.claims:
            for ref in claim.source_refs:
                if ref not in refs:
                    refs.append(ref)
        return refs

    def chapters(self) -> List[str]:
        return sorted({claim.chapter_id for claim in self.claims if claim.chapter_id})

    def agreement(self) -> str:
        """多章独立出现 → 独立验证；单章 → 单一来源。"""
        return "独立验证" if len(self.chapters()) >= 2 else "单一来源扩展"


def cluster_claims(claims: List[ClaimUnit], threshold: float = 0.28) -> List[Cluster]:
    """贪心聚类：按文本相似度合并 claim。

    ``threshold``: 2-gram Jaccard 阈值（默认 0.28，0.x verify_evidence 同源经验值）。
    同一聚类内 claim 顺序保持输入顺序（章序），保证确定性。
    """
    clusters: List[Cluster] = []
    grams_cache = [bigrams(claim.text) for claim in claims]
    for index, claim in enumerate(claims):
        placed = False
        for cluster in clusters:
            representative = bigrams(cluster.claims[0].text)
            if jaccard(grams_cache[index], representative) >= threshold:
                cluster.claims.append(claim)
                placed = True
                break
        if not placed:
            clusters.append(Cluster(claims=[claim]))
    return clusters


def merge_briefs(
    briefs: List[dict],
    *,
    threshold: float = 0.28,
    statement_types: bool = True,
) -> Dict:
    """把章节简报列表合并为全书资产骨架。

    返回 dict 含：
    - ``clusters``: 候选论点（argument 文本、evidence、章节分布、agreement）；
    - ``themes``: 去重后的主题列表；
    - ``concepts`` / ``actions`` / ``boundaries``: 原样汇集（去重）；
    - ``stats``: 合并统计。
    """
    claims: List[ClaimUnit] = []
    themes: List[str] = []
    concepts: List[dict] = []
    actions: List[dict] = []
    boundaries: List[dict] = []

    for brief_index, brief in enumerate(briefs):
        cid = brief.get("chapter_id", "")
        for theme in brief.get("themes", []):
            if theme not in themes:
                themes.append(theme)
        for claim in brief.get("claims", []):
            claims.append(ClaimUnit(
                text=claim.get("claim", ""),
                source_refs=list(claim.get("source_refs", [])),
                statement_type=claim.get("statement_type", "原文主张") if statement_types else "原文主张",
                chapter_id=cid,
                brief_index=brief_index,
            ))
        for concept in brief.get("concepts", []):
            concepts.append(concept)
        for action in brief.get("actions", []):
            actions.append(action)
        for boundary in brief.get("boundaries", []):
            boundaries.append(boundary)

    clusters = cluster_claims(claims, threshold=threshold)
    proposals = []
    for i, cluster in enumerate(clusters):
        proposals.append({
            "argument_id": f"A{i + 1:02d}",
            "argument": cluster.argument_text(),
            "statement_type": cluster.claims[0].statement_type,
            "source_refs": cluster.all_refs(),
            "evidence": [
                {"claim": c.text, "source_refs": list(c.source_refs)}
                for c in cluster.claims
            ],
            "chapters": cluster.chapters(),
            "agreement": cluster.agreement(),
        })

    return {
        "clusters": proposals,
        "themes": themes,
        "concepts": concepts,
        "actions": actions,
        "boundaries": boundaries,
        "stats": {
            "briefs": len(briefs),
            "claims": len(claims),
            "clusters": len(clusters),
            "compression": round(len(claims) / max(1, len(clusters)), 2),
        },
    }
