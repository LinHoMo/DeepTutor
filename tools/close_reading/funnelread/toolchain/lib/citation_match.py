"""引文与锚点的匹配判定：四态。

补上 ``verify_refs``（只查存在性）与 ``verify_evidence``（只查重叠分）之间的缺口：
**锚点存在，但引文根本没落在这个锚点里**——"引错了地方"。这比"重叠分低"更确定，
不该混在低分 review 里靠人眼发现。

四态（与 deep-read-summarize 的 ``citationVerification`` 对齐）：

- ``verified``：引文逐字出现在锚点所指文本中（**只归一空白，不做模糊匹配**）
- ``mismatch``：锚点存在，但引文不在该锚点里
- ``unverified``：无法判定——锚点缺失，或 claim 不是逐字引文（改写型）
- ``not_applicable``：没有可核的 claim 文本

纪律（这条比功能重要）：

1. **只对逐字引文判 mismatch**。``综合归纳``/``解读`` 本来就不该逐字命中，
   判 mismatch 会大面积误伤——它们留在 ``unverified``，交给重叠分与人工。
2. **不做模糊匹配**。归一空白之后仍要求子串包含；相似度判断是
   ``verify_evidence`` 的职责，两个检查不重叠。
3. 锚点不存在不判 mismatch——那是存在性问题，``verify_refs`` 已经报了。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

#: 允许逐字核验的论点性质。改写型不判 mismatch。
VERBATIM_STATEMENT_TYPES = frozenset({"原文主张", "", None})

#: 引号包住的片段优先作为核验目标（作者引原话时常见）。
QUOTED = re.compile(r"[“「『\"]([^”」』\"]{4,200})[”」』\"]")

_WS = re.compile(r"\s+")
#: 标点归一：中文句读与西文标点都去掉。只做这一步——不做同义词、不做模糊匹配。
_PUNCT = re.compile(r"[，。；：、！？,.;:!?（）()【】\[\]《》<>“”‘’\"'—－\-…·]+")

#: 片段短于此长度不参与判定（避免"市场"这类词恰好命中造成假 verified）。
MIN_FRAGMENT_CHARS = 6


def normalize(text: str) -> str:
    """归一空白与标点。**不做**同义词/字形/模糊处理——那会变成模糊匹配。

    去标点是必要的：同一句话在不同段落里可能用句号或逗号收尾
    （真书实测 S003-A10 就因"。"vs"，"被判成引错地方）。
    """
    return _PUNCT.sub("", _WS.sub("", str(text or "")))


def _sentences(text: str) -> List[str]:
    """按中英文句读切句，保留原标点信息（只用于切分）。"""
    parts = re.split(r"[。！？；\n]+", str(text or ""))
    return [p.strip() for p in parts if p.strip()]


def candidate_fragments(claim: str) -> List[str]:
    """从 claim 里取出要核验的片段，按长度降序。

    三层来源：
    1. 引号包住的片段（最可能是真正的逐字引文）；
    2. **逐句切分**——原文主张常是多句拼接的提炼，整条逐字出现不现实，
       但其中某一句往往逐字来自锚点；
    3. 整条 claim（兜底）。

    只保留归一后长度 ≥ ``MIN_FRAGMENT_CHARS`` 的片段，避免短词假命中。
    """
    text = str(claim or "").strip()
    if not text:
        return []
    candidates: List[str] = []
    candidates.extend(QUOTED.findall(text))
    candidates.extend(_sentences(text))
    candidates.append(text)
    seen = set()
    kept: List[str] = []
    for frag in candidates:
        key = normalize(frag)
        if not key or len(key) < MIN_FRAGMENT_CHARS or key in seen:
            continue
        seen.add(key)
        kept.append(frag)
    return sorted(kept, key=lambda f: len(normalize(f)), reverse=True)


def resolve_anchor_text(
    ref: str,
    paragraphs: Dict[str, str],
    by_page: Dict[str, List[str]],
) -> Optional[str]:
    """把锚点解析成它所指的原文文本；解析不出来返回 None。"""
    match = re.match(r"^(S\d{3})#C(\d{3})-P(\d{4})(?:(?:-|~)P(\d{4}))?$", ref or "")
    if match:
        sid, chapter, start, end = match.groups()
        end = end or start
        parts = [
            paragraphs.get(f"{sid}#C{chapter}-P{n:04d}", "")
            for n in range(int(start), int(end) + 1)
        ]
        text = "\n".join(p for p in parts if p)
        return text or None
    page = re.match(r"^S\d{3}#p\.(\d+)(?:-\d+)?$", ref or "")
    if page:
        text = "\n".join(by_page.get(page.group(1), []))
        return text or None
    return None


def _char_coverage(fragment: str, source: str) -> float:
    """fragment 的字符有多少比例出现在 source 里（不看顺序）。

    这是"这条引文讲的是不是同一段话"的下限判据——用来区分
    **改写型支撑**（措辞不同但讲同一件事）与**引错地方**（讲的根本是别的事）。
    不做顺序与语义判断，那超出确定性规则的能力边界。
    """
    key = normalize(fragment)
    src = normalize(source)
    if not key or not src:
        return 0.0
    # 逐字片段直接命中
    if key in src:
        return 1.0
    # 用 2-gram 覆盖率近似：中文按双字滑窗
    if len(key) < 2:
        return 1.0 if key in src else 0.0
    grams = [key[i:i + 2] for i in range(len(key) - 1)]
    hit = sum(1 for g in grams if g in src)
    return round(hit / len(grams), 4)


#: 字符覆盖率低于此值判"引错地方"。实测校准：真书里的改写型支撑通常在
#: 0.55–0.85，而"完全不同的段落"低于 0.15。取 0.35 留足改写余量。
MISMATCH_COVERAGE_FLOOR = 0.35


def judge_citation(
    *,
    claim: str,
    ref: str,
    statement_type: Optional[str],
    paragraphs: Dict[str, str],
    by_page: Dict[str, List[str]],
) -> Dict[str, str]:
    """判定一条引文与一个锚点的关系，返回 ``{status, detail, matched_fragment}``。"""
    fragments = candidate_fragments(claim)
    if not fragments:
        return {"status": "not_applicable", "detail": "没有可核的 claim 文本", "matched_fragment": ""}

    source = resolve_anchor_text(ref, paragraphs, by_page)
    if source is None:
        return {"status": "unverified", "detail": f"锚点无法解析：{ref}", "matched_fragment": ""}

    normalized_source = normalize(source)
    best_coverage = 0.0
    for fragment in fragments:
        key = normalize(fragment)
        if key and key in normalized_source:
            return {
                "status": "verified",
                "detail": f"引文逐字出现在 {ref}",
                "matched_fragment": fragment[:80],
            }
        best_coverage = max(best_coverage, _char_coverage(fragment, source))

    # 改写型：措辞不同但讲同一段话——判 verified（不是逐字，但有据）。
    if best_coverage >= MISMATCH_COVERAGE_FLOOR:
        return {
            "status": "verified",
            "detail": f"改写型支撑（覆盖率 {best_coverage:.0%}）出现在 {ref}",
            "matched_fragment": "",
        }

    # 走到这里：锚点存在，但这段原文与引文讲的根本不是一回事。
    if (statement_type or "") not in VERBATIM_STATEMENT_TYPES:
        return {
            "status": "unverified",
            "detail": f"改写型主张（{statement_type}）且覆盖率仅 {best_coverage:.0%}，不做判定",
            "matched_fragment": "",
        }
    return {
        "status": "mismatch",
        "detail": f"引文与 {ref} 所指段落无关（覆盖率 {best_coverage:.0%}）——引错地方",
        "matched_fragment": "",
    }


def summarize(judgements: List[Dict[str, str]]) -> Dict[str, int]:
    """四态计数。"""
    counts = {"verified": 0, "mismatch": 0, "unverified": 0, "not_applicable": 0}
    for item in judgements:
        status = item.get("status", "unverified")
        counts[status] = counts.get(status, 0) + 1
    return counts
