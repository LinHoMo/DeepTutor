"""ReadingPort —— 智能体解耦的唯一边界。

**协议只有四个动作**，任何一个能「读中文长文本并产出结构化 JSON」的执行体
都能实现：智能体、确定性规则读取器、人类工作表、远程 API 各存一行适配器。

这是 v2 架构的核心解耦点：``engine`` 与 ``core`` 完全不知道执行体是谁。
交换执行体不改内核；给新平台（Web/移动/其他 agent harness）接精读能力，
只需要实现这四个方法。

设计原则（与 CHARTER.md 呼应）：
- 协议传入的永远是**原文 + 锚点**，不是摘要——执行体必须看得到真源；
- 协议返回的 claim **必须带锚点**，由内核负责存在性校验（不信任执行体）；
- 失败显式：执行体读不了就返回空 + reason，内核降级记录，不静默假装读过。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Protocol, runtime_checkable


@dataclass
class Brief:
    """章节简报：一个章节的原始阅读痕迹（未跨章合并）。

    这是「真实阅读」的最小证据单元——每条 claim 都必须指向原文锚点。
    """

    chapter_id: str
    themes: List[str] = field(default_factory=list)
    claims: List[dict] = field(default_factory=list)      # {claim, source_refs, statement_type}
    actions: List[dict] = field(default_factory=list)     # {action, prerequisites, source_refs}
    boundaries: List[dict] = field(default_factory=list)  # {issue, type, source_refs}
    concepts: List[dict] = field(default_factory=list)    # {term, definition, source_refs}
    notes: str = ""

    def anchor_set(self) -> set:
        refs = set()
        for claim in self.claims:
            refs.update(claim.get("source_refs", []))
        for action in self.actions:
            refs.update(action.get("source_refs", []))
        for boundary in self.boundaries:
            refs.update(boundary.get("source_refs", []))
        for concept in self.concepts:
            refs.update(concept.get("source_refs", []))
        return refs


@dataclass
class ReadingTask:
    """一次阅读任务的输入：给执行体的最小完整上下文。

    ``text`` 是**带锚点标记的原文**（``<!-- S001#C003-P0002 -->`` 行），
    执行体可以直接引用锚点；引擎不传摘要或重排版。
    """

    source_id: str
    chapter_id: str
    title: str
    text: str                      # 带锚点标记的原文
    instruction: str = ""          # 范围/主题提示（thematic 时非空）
    scope: str = "full"

    def anchor_count(self) -> int:
        """本章带锚点的段落数（标记行形式 ``<!-- S001#C003-P0002 -->``）。"""
        from funnelread.core.refs import _PARA_MARKER_RE

        return len(_PARA_MARKER_RE.findall(self.text))


@runtime_checkable
class ReadingPort(Protocol):
    """阅读执行体协议：四个动作，全部可独立失败。

    实现者可以是：
    - ``AgentReader``    —— 通过任意 agent harness 的 LLM 阅读；
    - ``DeterministicReader`` —— 规则抽取（测试/离线基线用）；
    - ``HumanReader``    —— 人类工作表导入（批注 → claim）。
    """

    def read_chapter(self, task: ReadingTask) -> Brief:
        """精读一个章节，产出简报。读不了就返回空 claims + notes 说明，不编造。"""
        ...

    def propose_structure(self, text: str, source_id: str) -> List[dict]:
        """对无标题长文本提议语义切章（section map）。

        返回 ``[{chapter_id, heading, start_paragraph, end_paragraph}]``；
        内核负责校验连续覆盖、不重叠、不改写正文。无提议返回 []。
        """
        ...

    def answer_question(self, question: str, asset_text: str) -> dict:
        """读者验证：只凭资产文本回答问题。

        返回 ``{answer, used_arguments, can_answer_from_toc}``。
        用于 blind-review 协议的隔离读者环节；不实现可抛 NotImplementedError。
        """
        ...

    def review_merge(self, proposal: dict) -> dict:
        """合并提案复核：确认跨章聚类后的论点没有新增主张。

        返回 ``{approved: bool, edits: [...], reason: str}``。
        默认实现可以无条件 approve（确定性读取器场景）。
        """
        ...


class ReaderError(RuntimeError):
    """执行体失败。引擎捕获后记录并降级，不让单章失败毁掉整本书。"""


class BaseReader:
    """可继承的最小实现：四个动作默认抛 NotImplementedError 或返回安全空值。"""

    def read_chapter(self, task: ReadingTask) -> Brief:  # pragma: no cover - interface
        raise NotImplementedError("this reader cannot read chapters")

    def propose_structure(self, text: str, source_id: str) -> List[dict]:  # pragma: no cover
        return []

    def answer_question(self, question: str, asset_text: str) -> dict:  # pragma: no cover
        raise NotImplementedError("this reader cannot answer questions")

    def review_merge(self, proposal: dict) -> dict:  # pragma: no cover
        return {"approved": True, "edits": [], "reason": "auto-approve (base reader)"}
