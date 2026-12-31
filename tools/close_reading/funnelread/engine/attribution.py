"""三态证据处置：verify / re-attribute / flag。

借鉴 [citation-guard](https://github.com/GooTec/citation-guard) 的 **propose/dispose 分离**：

- **propose**（找候选）：确定性字面检索（BM25 式词频打分），不引入模型；
- **dispose**（做否决）：用现有 2-gram 重叠 + 数字核对做严格判定。

三态含义：
- ``verified``    ：所引锚点确实支持这条 claim；
- ``re_attributed``：原锚点不支持，但书里**别处**有支持 → 改指到正确段落；
- ``flagged``     ：书里找不到支持 → 必须人工复核，不得静默通过。

**为什么重要**：我们现在的 ``verify_evidence`` 只给分数，不给处置。
装配时锚点选错（内容在书里、但引到了别的段）是真实高频错误，
re-attribution 能自动修复它，而不是让人逐条翻。

诚实边界：字面检索分不清"支持"与"反驳"（citation-guard 也承认这点）。
所以 ``re_attributed`` 只移动指针，不改变论点性质；``flagged`` 一律进人工队列。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from funnelread.core.refs import AnchorIndex

VERIFIED = "verified"
RE_ATTRIBUTED = "re_attributed"
FLAGGED = "flagged"

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]+")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_STOP = set("的 了 和 是 在 对 为 有 被 把 这 那 与 及 也 就 而 其 中 上 下 不 一 个".split())

# 判定阈值（与 toolchain 的 EVIDENCE_LOW_OVERLAP_THRESHOLD 对齐）
MIN_SUPPORT = 0.15
# re-attribution 候选数
TOP_K = 3


def tokens(text: str) -> List[str]:
    """中英混合切分：中文按 2-gram，英文按词。"""
    out: List[str] = []
    for run in _CJK.findall(text):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i: i + 2] for i in range(len(run) - 1))
    out.extend(w.lower() for w in _WORD.findall(text))
    return [t for t in out if t not in _STOP]


def overlap(claim: str, passage: str) -> float:
    """claim 的词元有多大比例出现在 passage 里（0–1）。"""
    claim_tokens = tokens(claim)
    if not claim_tokens:
        return 0.0
    passage_set = set(tokens(passage))
    hit = sum(1 for t in claim_tokens if t in passage_set)
    return hit / len(claim_tokens)


def numbers_match(claim: str, passage: str) -> bool:
    """claim 里的数字必须都出现在 passage 里。"""
    claimed = set(_NUMBER.findall(claim))
    if not claimed:
        return True
    available = set(_NUMBER.findall(passage))
    return claimed <= available


@dataclass
class Disposition:
    """一条 claim 的处置结果。"""

    argument_id: str
    claim: str
    state: str
    original_refs: List[str] = field(default_factory=list)
    new_refs: List[str] = field(default_factory=list)
    score: float = 0.0
    reason: str = ""

    def to_dict(self) -> Dict:
        return {
            "argument_id": self.argument_id,
            "state": self.state,
            "original_refs": list(self.original_refs),
            "new_refs": list(self.new_refs),
            "score": round(self.score, 3),
            "reason": self.reason,
            "claim": self.claim[:80],
        }


@dataclass
class AuditResult:
    dispositions: List[Disposition] = field(default_factory=list)

    def counts(self) -> Dict[str, int]:
        result = {VERIFIED: 0, RE_ATTRIBUTED: 0, FLAGGED: 0}
        for item in self.dispositions:
            result[item.state] = result.get(item.state, 0) + 1
        return result

    @property
    def ok(self) -> bool:
        """有 flagged 就不算通过——它必须人工复核。"""
        return not any(d.state == FLAGGED for d in self.dispositions)

    def flagged(self) -> List[Disposition]:
        return [d for d in self.dispositions if d.state == FLAGGED]

    def to_dict(self) -> Dict:
        return {
            "ok": self.ok,
            "counts": self.counts(),
            "total": len(self.dispositions),
            "dispositions": [d.to_dict() for d in self.dispositions],
        }


class Retriever:
    """确定性候选检索（BM25 式词频打分，无需模型）。"""

    def __init__(self, anchors: AnchorIndex):
        self.refs: List[str] = sorted(anchors.paragraphs)
        self.texts: Dict[str, str] = dict(anchors.paragraphs)
        self._token_sets: Dict[str, Counter] = {}
        df: Counter = Counter()
        for ref in self.refs:
            bag = Counter(tokens(self.texts[ref]))
            self._token_sets[ref] = bag
            for token in bag:
                df[token] += 1
        total = max(1, len(self.refs))
        # IDF：罕见词权重高
        self.idf: Dict[str, float] = {
            token: math.log((total - count + 0.5) / (count + 0.5) + 1.0)
            for token, count in df.items()
        }
        self.avg_len = (
            sum(sum(bag.values()) for bag in self._token_sets.values()) / total
            if total else 1.0
        )

    def search(self, claim: str, k: int = TOP_K) -> List[Tuple[str, float]]:
        """返回 top-k 候选段落及其 BM25 分数。"""
        query = tokens(claim)
        if not query:
            return []
        scores: List[Tuple[str, float]] = []
        for ref in self.refs:
            bag = self._token_sets[ref]
            length = sum(bag.values()) or 1
            score = 0.0
            for token in query:
                freq = bag.get(token, 0)
                if not freq:
                    continue
                idf = self.idf.get(token, 0.0)
                denom = freq + 1.2 * (1 - 0.75 + 0.75 * length / self.avg_len)
                score += idf * (freq * 2.2) / denom
            if score > 0:
                scores.append((ref, score))
        scores.sort(key=lambda pair: -pair[1])
        return scores[:k]


def audit_asset(asset: Dict, anchors: AnchorIndex) -> AuditResult:
    """对一份资产做三态处置。

    只读，不改资产——调用方决定是否应用 ``new_refs``。
    """
    result = AuditResult()
    retriever = Retriever(anchors)
    for argument in asset.get("core_arguments") or []:
        aid = argument.get("argument_id", "")
        refs = list(argument.get("source_refs") or [])
        for evidence in argument.get("evidence") or []:
            claim = str(evidence.get("claim", ""))
            ev_refs = list(evidence.get("source_refs") or refs)
            result.dispositions.append(
                _dispose(aid, claim, ev_refs, anchors, retriever))
    return result


def _dispose(argument_id: str, claim: str, refs: List[str],
             anchors: AnchorIndex, retriever: Retriever) -> Disposition:
    """单条 claim 的 propose → dispose。"""
    if not claim.strip():
        return Disposition(argument_id, claim, FLAGGED, refs, reason="claim 为空")

    # --- dispose 第一轮：原锚点是否支持 ---
    best_score = 0.0
    for ref in refs:
        passage = anchors.text(ref)
        if passage is None:
            continue
        score = overlap(claim, passage)
        if not numbers_match(claim, passage):
            score = min(score, MIN_SUPPORT - 0.01)  # 数字对不上，直接降级
        best_score = max(best_score, score)
    if best_score >= MIN_SUPPORT:
        return Disposition(argument_id, claim, VERIFIED, refs, refs, best_score,
                           "所引锚点支持该 claim")

    # --- propose：确定性检索找候选 ---
    candidates = retriever.search(claim, TOP_K)
    # --- dispose 第二轮：严格复核候选 ---
    for ref, _bm25 in candidates:
        if ref in refs:
            continue
        passage = anchors.text(ref)
        if passage is None:
            continue
        if not numbers_match(claim, passage):
            continue
        score = overlap(claim, passage)
        if score >= MIN_SUPPORT:
            return Disposition(
                argument_id, claim, RE_ATTRIBUTED, refs, [ref], score,
                f"原锚点不支持，改指到 {ref}（字面支持度 {score:.2f}）",
            )

    return Disposition(
        argument_id, claim, FLAGGED, refs, [],
        best_score,
        "书里找不到支持该 claim 的段落，必须人工复核",
    )
