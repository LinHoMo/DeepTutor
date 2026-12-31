"""标题层级路径（section_path）的唯一实现。

为什么需要它：块只有 `chapter_id` 时，读者拿到 `S002#C025-P0001` 并不知道这句话
在书的哪一层——是"第五部分"下的小节，还是某一节里的子标题。`section_path`
给出"部 → 章 → 节"的完整标题链，用于引用展示与跨块去重时的层级判断。

来源：`content.md` 里的章节标记 `<!-- S002#C004 -->` + 紧随其后的 `## 标题`。
标题级别由 `#` 个数决定；级跳（`##` 直接到 `####`）按最近的小级别祖先继承。
"""

from __future__ import annotations

import re
from typing import Dict, List, Sequence

CHAPTER_MARKER_RE = re.compile(r"^<!--\s*(?P<source>S\d{3})#(?P<chapter>C\d{3})\s*-->$")
HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>.+?)\s*$")
PAGES_NOTE_RE = re.compile(r"^<!--\s*pages:")


def iter_sections(text: str) -> List[Dict[str, object]]:
    """按文档顺序返回每一章的 {chapter_id, title, level, path}。"""
    sections: List[Dict[str, object]] = []
    stack: List[tuple] = []  # [(level, title), ...]
    pending: str | None = None

    for line in text.splitlines():
        marker = CHAPTER_MARKER_RE.match(line.strip())
        if marker:
            pending = marker.group("chapter")
            continue
        if pending is None or PAGES_NOTE_RE.match(line.strip()):
            continue
        heading = HEADING_RE.match(line.strip())
        if not heading:
            continue
        level = len(heading.group("hashes"))
        title = heading.group("title").strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        sections.append(
            {
                "chapter_id": pending,
                "title": title,
                "level": level,
                "path": [item[1] for item in stack],
            }
        )
        pending = None
    return sections


def path_by_chapter(text: str) -> Dict[str, List[str]]:
    return {item["chapter_id"]: list(item["path"]) for item in iter_sections(text)}


def as_text(path: Sequence[str]) -> str:
    return " > ".join(path)
