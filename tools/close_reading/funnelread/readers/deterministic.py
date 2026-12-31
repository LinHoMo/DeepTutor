"""确定性读取器：零模型调用的规则抽取基线。

定位：
1. **测试**——证明引擎可以在没有任何智能体的情况下走完全流程；
2. **基线**——给智能体阅读提供「机器能拿到的下限」，智能体产出必须优于它；
3. **离线场景**——无网络/无模型预算时仍能产出带锚点的结构化资产骨架。

抽取规则刻意保守：只提取**原文中的原句**（首句为 claim、含数字句为 evidence），
不做任何归纳或解读；statement_type 一律「原文主张」。
这不是「智能阅读」，但它证明了协议边界是真实的：换掉这一行，智能体进来，
其余 100% 不变。
"""

from __future__ import annotations

import json
import re
from typing import List

from funnelread.core.ident import PARAGRAPH_REF_RE_STRICT
from funnelread.engine.port import BaseReader, Brief, ReadingTask

_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?])\s*")


def _question_terms(text: str) -> set[str]:
    """Match adjacent Han characters, words and exact numeric values."""
    return set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text)) | set(
        re.findall(r"[a-z]+|\d+(?:\.\d+)?", text.lower())
    )


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]


class DeterministicReader(BaseReader):
    """规则读取器：句级抽取，全部 claim 带真实锚点。"""

    def __init__(self, *, claims_per_chapter: int = 5, min_sentence_len: int = 12):
        self.claims_per_chapter = claims_per_chapter
        self.min_sentence_len = min_sentence_len

    # ---------- ReadingPort ----------

    def read_chapter(self, task: ReadingTask) -> Brief:
        brief = Brief(chapter_id=task.chapter_id)
        # 提取段落：标记行 → (ref, 正文)
        paragraphs = self._paragraphs(task.text)
        if not paragraphs:
            brief.notes = "章节无带锚点段落，未产出 claim"
            return brief

        picked = 0
        for ref, body in paragraphs:
            for sentence in _sentences(body):
                if len(sentence) < self.min_sentence_len:
                    continue
                if picked >= self.claims_per_chapter:
                    break
                brief.claims.append({
                    "claim": sentence,
                    "source_refs": [ref],
                    "statement_type": "原文主张",
                })
                picked += 1
            if picked >= self.claims_per_chapter:
                break
        brief.themes = [task.title]
        if not brief.claims:
            brief.notes = "章节句子均短于阈值，未产出 claim"
        return brief

    def answer_question(self, question: str, asset_text: str) -> dict:
        """Return a cited excerpt from the supplied asset, never an inferred answer."""
        arguments = json.loads(asset_text).get("core_arguments", [])
        terms = _question_terms(question)
        numbers = {t for t in terms if t[0].isdigit()}
        best = None
        best_score = 0.0
        for item in arguments:
            text = item.get("argument", "")
            if not text or not item.get("argument_id") or not item.get("source_refs"):
                continue
            candidate = _question_terms(text)
            if not terms or not numbers.issubset(candidate):
                continue
            score = len(terms & candidate) / len(terms)
            if score > best_score:
                best, best_score = item, score
        if best is None or best_score < 0.5:
            return {"needs_clarification": "找不到足够匹配的带出处论点，请补充书里的关键词。"}
        refs = "、".join(best["source_refs"])
        return {
            "answer": f"相关论点摘录（字面匹配）：{best['argument']}（{refs}）",
            "used_arguments": [best["argument_id"]],
            "can_answer_from_toc": False,
        }

    def propose_structure(self, text: str, source_id: str) -> List[dict]:
        # 确定性读取器不做语义切章（返回空 = 交还内核按单章处理）
        return []

    def review_merge(self, proposal: dict) -> dict:
        # 确定性聚类无新增主张，直接通过
        return {"approved": True, "edits": [], "reason": "deterministic merge: no new claims"}

    # ---------- 内部 ----------

    @staticmethod
    def _paragraphs(text: str) -> List[tuple]:
        result: List[tuple] = []
        current_ref = ""
        buffer: List[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            m = PARAGRAPH_REF_RE_STRICT.match(stripped) if stripped.startswith("<!--") else None
            if m is None and stripped.startswith("<!--") and stripped.endswith("-->"):
                marker = stripped[4:-3].strip()
                m = PARAGRAPH_REF_RE_STRICT.match(marker)
            if m:
                if current_ref and buffer:
                    result.append((current_ref, "\n".join(buffer).strip()))
                current_ref = m.group(0)
                buffer = []
            elif not stripped.startswith("<!--"):
                buffer.append(line)
        if current_ref and buffer:
            result.append((current_ref, "\n".join(buffer).strip()))
        return result
