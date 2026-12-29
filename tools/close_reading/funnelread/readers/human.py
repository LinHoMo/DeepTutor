"""人类读取器：把人的批注导入为章节简报。

阅读不必全部由 AI 完成。人类读某一章后，按简单格式写批注，
本模块把它导入为合法的 Brief——锚点由内核校验，缺锚点的条目
进入 ``rejected`` 列表而不是静默丢失。

批注格式（Markdown，工作表模板见 ``funnelread/projects/personal.py`` 生成的模板）::

    ### claim | 主张文本
    refs: S001#C003-P0002, S001#C003-P0004
    type: 原文主张

    ### action | 行动步骤
    refs: S001#C003-P0005

    ### boundary | 局限说明
    refs: S001#C004-P0001
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from funnelread.engine.port import BaseReader, Brief, ReadingTask

_ENTRY_RE = re.compile(r"^###\s+(claim|action|boundary|concept)\s*\|\s*(.+)$", re.MULTILINE)
_REFS_RE = re.compile(r"^refs:\s*(.+)$", re.MULTILINE)
_TYPE_RE = re.compile(r"^type:\s*(.+)$", re.MULTILINE)

_STATEMENT_TYPES = ("原文主张", "综合归纳", "解读")


class HumanReader(BaseReader):
    """从批注工作表导入人类阅读痕迹。"""

    def __init__(self, worksheet_path: Optional[str | Path] = None):
        self.worksheet_path = Path(worksheet_path) if worksheet_path else None
        self.rejected: List[Dict] = []  # 缺锚点条目（透明呈现，不静默丢弃）

    # ---------- ReadingPort ----------

    def read_chapter(self, task: ReadingTask) -> Brief:
        if not self.worksheet_path or not self.worksheet_path.exists():
            brief = Brief(chapter_id=task.chapter_id)
            brief.notes = "人类批注工作表不存在，本章未导入"
            return brief
        entries = self.parse_worksheet(self.worksheet_path.read_text(encoding="utf-8"))
        chapter_entries = [e for e in entries if e["chapter_id"] == task.chapter_id]
        brief = Brief(chapter_id=task.chapter_id)
        for entry in chapter_entries:
            if not entry["source_refs"]:
                self.rejected.append(entry)
                continue
            kind = entry["kind"]
            target = {"claim": brief.claims, "action": brief.actions,
                      "boundary": brief.boundaries, "concept": brief.concepts}[kind]
            item = {"source_refs": entry["source_refs"]}
            if kind == "claim":
                item["claim"] = entry["text"]
                item["statement_type"] = entry["statement_type"]
            elif kind == "action":
                item["action"] = entry["text"]
            elif kind == "boundary":
                item["issue"] = entry["text"]
                item["type"] = entry.get("boundary_type", "局限")
            else:
                item["term"] = entry["text"].split("：")[0]
                item["definition"] = entry["text"].split("：", 1)[-1]
            target.append(item)
        if not chapter_entries:
            brief.notes = f"工作表中无 {task.chapter_id} 的批注"
        return brief

    # ---------- 解析 ----------

    def parse_worksheet(self, text: str, default_chapter: str = "") -> List[Dict]:
        """解析批注工作表。``chapter:`` 行可切换章节上下文。"""
        entries: List[Dict] = []
        current_chapter = default_chapter
        matches = list(_ENTRY_RE.finditer(text))
        for i, match in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = text[match.start():end]
            chapter_line = re.search(r"^chapter:\s*(\S+)", body, re.MULTILINE)
            if chapter_line:
                current_chapter = chapter_line.group(1)
            refs_match = _REFS_RE.search(body)
            type_match = _TYPE_RE.search(body)
            refs = []
            if refs_match:
                refs = [r.strip() for r in refs_match.group(1).split(",") if r.strip()]
            entry = {
                "kind": match.group(1),
                "text": match.group(2).strip(),
                "chapter_id": current_chapter,
                "source_refs": refs,
                "statement_type": type_match.group(1).strip() if type_match else "原文主张",
            }
            if entry["statement_type"] not in _STATEMENT_TYPES:
                entry["statement_type"] = "原文主张"
            entries.append(entry)
        return entries

    def propose_structure(self, text: str, source_id: str) -> List[dict]:
        return []

    def review_merge(self, proposal: dict) -> dict:
        # 人类合并复核走工作表的「合并确认」区；默认不通过，强制显式确认
        return {"approved": False, "edits": [], "reason": "human reader: merge needs explicit sign-off"}
