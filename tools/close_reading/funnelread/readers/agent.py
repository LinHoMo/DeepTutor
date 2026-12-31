"""智能体读取器：把任意 agent harness 接入 ReadingPort。

本模块**不绑定任何具体 harness**：构造时注入一个 ``runner`` 回调，
它接收结构化的 prompt dict，返回结构化的结果 dict。这样：

- 换 harness = 换一个 ``runner``（十行以内）；
- 测试时注入 fake runner，无需真实模型；
- prompt 构造与结果校验都留在本仓库，保证跨 harness 一致性。

runner 契约::

    runner(prompt: dict) -> dict

    prompt: {"action": "read_chapter"|"propose_structure"|"answer_question"|"review_merge",
             ...action-specific fields...}
    返回:   与 ReadingPort 对应方法的返回结构一致的 dict（JSON 兼容）。
    抛异常 = 该动作失败（引擎捕获、记录、降级）。
"""

from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional

from funnelread.engine.port import BaseReader, Brief, ReadingTask

Runner = Callable[[Dict], Dict]

# 期望 claim 必带锚点；缺失锚点的 claim 在适配层直接丢弃（内核再做存在性校验）
_ANCHOR_RE = re.compile(r"S\d{3}#C\d{3}-P\d{4}")


class AgentReader(BaseReader):
    """通过注入的 runner 回调执行智能阅读。"""

    def __init__(
        self,
        runner: Runner,
        *,
        claims_per_chapter: int = 6,
        strict_anchors: bool = True,
    ):
        self.runner = runner
        self.claims_per_chapter = claims_per_chapter
        self.strict_anchors = strict_anchors

    # ---------- ReadingPort ----------

    def read_chapter(self, task: ReadingTask) -> Brief:
        prompt = {
            "action": "read_chapter",
            "source_id": task.source_id,
            "chapter_id": task.chapter_id,
            "title": task.title,
            "text": task.text,
            "scope": task.scope,
            "instruction": task.instruction,
            "requirements": {
                "max_claims": self.claims_per_chapter,
                "every_claim_needs_anchor": True,
                "statement_types": ["原文主张", "综合归纳", "解读"],
                "no_new_claims_in_merge": True,
            },
            "output_format": BRIEF_FORMAT,
        }
        result = self.runner(prompt)
        return self._parse_brief(result, task.chapter_id)

    def propose_structure(self, text: str, source_id: str) -> List[dict]:
        result = self.runner({
            "action": "propose_structure",
            "source_id": source_id,
            "text": text,
            "output_format": STRUCTURE_FORMAT,
        })
        return self._parse_structure(result)

    def answer_question(self, question: str, asset_text: str) -> dict:
        result = self.runner({
            "action": "answer_question",
            "question": question,
            "asset_text": asset_text,
        })
        return {
            "answer": result.get("answer", ""),
            "used_arguments": result.get("used_arguments", []),
            "can_answer_from_toc": bool(result.get("can_answer_from_toc", False)),
        }

    def review_merge(self, proposal: dict) -> dict:
        result = self.runner({
            "action": "review_merge",
            "proposal": proposal,
        })
        approved = bool(result.get("approved", False))
        return {
            "approved": approved,
            "edits": result.get("edits", []),
            "reason": result.get("reason", ""),
        }

    # ---------- 解析与防线 ----------

    def _parse_brief(self, result: Dict, chapter_id: str) -> Brief:
        brief = Brief(chapter_id=chapter_id)
        brief.themes = [str(t) for t in result.get("themes", [])][:5]
        brief.notes = str(result.get("notes", ""))
        for claim in result.get("claims", []):
            if not isinstance(claim, dict):
                continue
            refs = [r for r in claim.get("source_refs", []) if isinstance(r, str)]
            text = str(claim.get("claim", "")).strip()
            if not text:
                continue
            if self.strict_anchors:
                # 每个 claim 至少要有一个锚点引用，否则丢弃（防线：宁可少、不可编）
                if not any(_ANCHOR_RE.match(r) for r in refs):
                    brief.notes = (brief.notes + " | 丢弃无锚点 claim").strip(" |")
                    continue
            brief.claims.append({
                "claim": text,
                "source_refs": refs,
                "statement_type": claim.get("statement_type", "原文主张"),
            })
        for section in ("actions", "boundaries", "concepts"):
            target = getattr(brief, section)
            for item in result.get(section, []):
                if isinstance(item, dict) and item.get("source_refs"):
                    target.append(item)
        return brief

    def _parse_structure(self, result: Dict) -> List[dict]:
        sections = []
        for section in result.get("sections", []):
            if not isinstance(section, dict):
                continue
            try:
                sections.append({
                    "chapter_id": str(section["chapter_id"]),
                    "heading": str(section["heading"]),
                    "start_paragraph": int(section["start_paragraph"]),
                    "end_paragraph": int(section["end_paragraph"]),
                })
            except (KeyError, TypeError, ValueError):
                continue
        return sections


# 给执行体的输出格式说明（随 prompt 下发，跨 harness 一致）
BRIEF_FORMAT = {
    "themes": ["主题词（≤4 个）"],
    "claims": [
        {
            "claim": "一条完整主张（原句或严格压缩，不改写数字）",
            "source_refs": ["Sxxx#Cxxx-Pxxxx"],
            "statement_type": "原文主张 | 综合归纳 | 解读",
        }
    ],
    "actions": [{"action": "步骤", "prerequisites": ["前置"], "source_refs": ["Sxxx#Cxxx-Pxxxx"]}],
    "boundaries": [{"issue": "局限/反例", "type": "局限|争议|事实风险|信息缺失", "source_refs": ["Sxxx#Cxxx-Pxxxx"]}],
    "concepts": [{"term": "术语", "definition": "作者定义", "source_refs": ["Sxxx#Cxxx-Pxxxx"]}],
    "notes": "未读到/放弃的说明（可选）",
}

STRUCTURE_FORMAT = {
    "sections": [
        {"chapter_id": "C001", "heading": "章节标题", "start_paragraph": 1, "end_paragraph": 5}
    ],
}
