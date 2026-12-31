"""读者验证：含「问题不清楚就先澄清」的诚实回答。

借鉴 [SageSpace](https://github.com/LuckyWZhang/SageSpace) 的机制：
问题有歧义时，**暂停并请求澄清**，而不是硬给一个看似合理的答案。

**为什么重要**：盲评（blind review）里最常见的假信号，是读者/模型对
一个本身模糊的问题给出了自信的回答。那既不是"读懂了"，也不是"没读懂"，
而是**测不出东西**。把这种情形显式记为 ``needs_clarification``，
比算成正确或错误都更诚实。

判定依据（全部可解释）：
1. 问题为空或过短；
2. 问题含指代词（"它""这个""那件事"）但没有可解析的先行词；
3. 问题问的是资产里**根本没有的主题**（字面覆盖率极低）——这可能是
   "问题超出本书范围"，也可能是"问法不对"，两种都需要澄清。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol

from funnelread.engine.attribution import tokens

# 指代词：出现但没有先行词时，问题不可判定
ANAPHORA = ("它", "这个", "那个", "这件事", "那件事", "上述", "该主张", "此说",
            "it", "this", "that", "they", "these", "those")

MIN_QUESTION_CHARS = 4
# 问题词元在资产里的覆盖率低于此值 → 视为"可能超出范围/问法不对"
MIN_COVERAGE = 0.15


@dataclass
class Clarification:
    """一次需要澄清的判定。"""

    needs_clarification: bool
    reason: str = ""
    suggestions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "needs_clarification": self.needs_clarification,
            "reason": self.reason,
            "suggestions": list(self.suggestions),
        }


class Answerer(Protocol):
    def answer_question(self, question: str, asset_text: str) -> dict: ...


def _normalize(text: str) -> str:
    return " ".join(str(text or "").split())


def assess(question: str, asset_text: str) -> Clarification:
    """判断一个问题是否**可被这本书回答**。"""
    q = _normalize(question)
    if not q:
        return Clarification(True, "问题为空", ["请说明你想问的具体主张或概念"])
    if len(q) < MIN_QUESTION_CHARS:
        return Clarification(
            True, f"问题过短（{len(q)} 字符），无法确定指向",
            ["把问题写完整：你在问哪一条主张、哪个概念、哪个章节"],
        )

    # 指代但无先行词：只有问题本身，没有上下文
    lowered = q.lower()
    hits = [word for word in ANAPHORA if word in q or word in lowered]
    if hits:
        return Clarification(
            True, f"问题含指代词（{'/'.join(hits[:3])}）但没有明确指向",
            ["把指代词替换成具体对象，例如把「它说得对吗」改成「止损优先这条主张有依据吗」"],
        )

    question_tokens = set(tokens(q))
    if not question_tokens:
        return Clarification(True, "问题里没有可检索的实词", ["换一种更具体的问法"])
    asset_tokens = set(tokens(asset_text))
    covered = len(question_tokens & asset_tokens) / len(question_tokens)
    if covered < MIN_COVERAGE:
        return Clarification(
            True,
            f"资产里几乎找不到与问题相关的词（覆盖率 {covered:.0%}）——"
            "可能超出本书范围，也可能问法不对",
            ["确认这本书是否讨论该主题", "换用书中出现过的术语再问"],
        )
    return Clarification(False)


@dataclass
class ReviewOutcome:
    """一次读者验证的完整结果。"""

    question: str
    answer: str = ""
    used_arguments: List[str] = field(default_factory=list)
    can_answer_from_toc: bool = False
    clarification: Optional[Clarification] = None

    @property
    def usable(self) -> bool:
        """是否构成有效验证信号（需要澄清的不算）。"""
        return not (self.clarification and self.clarification.needs_clarification)

    def to_dict(self) -> Dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "used_arguments": list(self.used_arguments),
            "can_answer_from_toc": self.can_answer_from_toc,
            "usable": self.usable,
            "clarification": self.clarification.to_dict() if self.clarification else None,
        }


def ask(answerer: Answerer, question: str, asset_text: str) -> ReviewOutcome:
    """向执行体提问；先判定是否可答，再决定是否真的调用。"""
    clarification = assess(question, asset_text)
    if clarification.needs_clarification:
        # 不调用执行体——避免"对模糊问题给出自信答案"的假信号
        return ReviewOutcome(question=question, clarification=clarification)
    raw = answerer.answer_question(question, asset_text) or {}
    if raw.get("needs_clarification"):
        return ReviewOutcome(
            question=question, clarification=Clarification(True, str(raw["needs_clarification"]))
        )
    return ReviewOutcome(
        question=question,
        answer=str(raw.get("answer", "")),
        used_arguments=list(raw.get("used_arguments") or []),
        can_answer_from_toc=bool(raw.get("can_answer_from_toc", False)),
        clarification=clarification,
    )