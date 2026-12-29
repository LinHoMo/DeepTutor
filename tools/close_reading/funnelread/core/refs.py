"""锚点解析：引用 ↔ 提取层（content/parents/children）的存在性判定与取回。

从 v2 起，这是唯一负责「引用是否真实存在」的模块。三个输入形态都被支持：

1. 提取目录（含 ``content.md`` + ``parents.jsonl``）——磁盘形态；
2. ``anchors`` dict（``{ref: text}``）——内存形态，供引擎与测试直接注入；
3. manifest 的 markers 集（与 0.x ``build_markers`` 兼容的集合形态）。

区间引用要求起止锚点都存在；页引用要求每个页号都有声明；
节引用要求标题在正文中出现。语义与 0.x ``scripts/lib/blocks.ref_exists`` 一致。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

from funnelread.core.ident import PAGE_REF_RE, PARA_REF_RE, SECTION_REF_RE, parse_ref

REF_KEYS = {"source_refs", "basis_refs"}


@dataclass
class AnchorIndex:
    """引用存在性判定的统一入口（v2）。

    ``paragraphs``: ``{完整锚点: 段落原文}``
    ``pages``:      ``{页号字符串: [段落原文]}``
    ``headings``:   正文中出现过的标题文本集合（section 引用用）
    """

    paragraphs: Dict[str, str] = field(default_factory=dict)
    pages: Dict[str, List[str]] = field(default_factory=dict)
    headings: set = field(default_factory=set)

    # ---------- 构造 ----------

    @classmethod
    def from_text(cls, text: str) -> "AnchorIndex":
        """从带锚点标记的正文构建（``<!-- S001#C003-P0002 -->`` 等标记）。"""
        index = cls()
        current_ref = ""
        pending_pages: List[int] = []
        buffer: List[str] = []

        def flush() -> None:
            nonlocal buffer
            body = "\n".join(buffer).strip()
            buffer = []
            if not body:
                return
            if current_ref:
                index.paragraphs[current_ref] = body
                for page in pending_pages:
                    index.pages.setdefault(str(page), []).append(body)

        for line in text.splitlines():
            stripped = line.strip()
            if not (stripped.startswith("<!--") and stripped.endswith("-->")):
                buffer.append(line)
                continue
            flush()
            ref = _paragraph_marker_ref(stripped)
            if ref:
                current_ref = ref
            elif _chapter_marker_ref(stripped):
                current_ref = ""
                pending_pages = []
            else:
                pages = _page_annotation(stripped)
                if pages:
                    pending_pages = pages
        flush()
        index.headings = {line.lstrip("#").strip() for line in text.splitlines()
                          if line.lstrip().startswith("#")}
        return index

    @classmethod
    def from_extract_dir(cls, extract_dir: str | Path) -> "AnchorIndex":
        """从提取目录读取 parents.jsonl / content.md 构建。"""
        extract_dir = Path(extract_dir)
        content = extract_dir / "content.md"
        index = cls.from_text(content.read_text(encoding="utf-8")) if content.exists() else cls()
        # A parent can span pages. Its complete text is a fallback only where
        # no paragraph-level page attribution was available in the source.
        annotated_pages = set(index.pages)
        parents = extract_dir / "parents.jsonl"
        if parents.exists():
            for line in parents.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                ref = record.get("ref") or record.get("id") or record.get("block_id")
                text = record.get("text") or record.get("body") or ""
                if ref:
                    index.paragraphs.setdefault(ref, text)
                for page in record.get("pages") or []:
                    if str(page) not in annotated_pages:
                        index.pages.setdefault(str(page), []).append(text)
        return index

    def merge(self, other: "AnchorIndex") -> None:
        self.paragraphs.update(other.paragraphs)
        for page, texts in other.pages.items():
            self.pages.setdefault(page, []).extend(texts)
        self.headings |= other.headings

    # ---------- 判定与取回 ----------

    def exists(self, ref: str) -> bool:
        parsed = parse_ref(ref)
        kind = parsed["kind"]
        if kind == "paragraph":
            first = f"{parsed['source']}#{parsed['chapter']}-P{parsed['start']:04d}"
            last = f"{parsed['source']}#{parsed['chapter']}-P{parsed['end']:04d}"
            return first in self.paragraphs and last in self.paragraphs
        if kind == "page":
            return all(str(n) in self.pages for n in range(parsed["start"], parsed["end"] + 1))
        if kind == "section":
            return bool(parsed["heading"]) and parsed["heading"] in self.headings
        return False

    def text(self, ref: str) -> Optional[str]:
        """取回引用指向的原文（区间拼接、页取该页全部段落、节取标题行之后正文首个命中段）。
        取不到返回 None——不猜、不造。"""
        parsed = parse_ref(ref)
        kind = parsed["kind"]
        if kind == "paragraph":
            parts: List[str] = []
            for n in range(parsed["start"], parsed["end"] + 1):
                key = f"{parsed['source']}#{parsed['chapter']}-P{n:04d}"
                if key not in self.paragraphs:
                    return None
                parts.append(self.paragraphs[key])
            return "\n\n".join(parts)
        if kind == "page":
            parts = []
            for n in range(parsed["start"], parsed["end"] + 1):
                texts = self.pages.get(str(n))
                if not texts:
                    return None
                parts.extend(texts)
            return "\n\n".join(parts)
        if kind == "section":
            return self.paragraphs.get(ref)
        return None

    def refs_of_source(self, source_id: str) -> List[str]:
        return sorted(ref for ref in self.paragraphs if ref.startswith(f"{source_id}#"))

    def chapter_refs(self, source_id: str, chapter_id: str) -> List[str]:
        prefix = f"{source_id}#{chapter_id}-P"
        return sorted(ref for ref in self.paragraphs if ref.startswith(prefix))

    def __len__(self) -> int:
        return len(self.paragraphs)


# ---------- 兼容形态（0.x 迁移期使用） ----------


def ref_exists(ref: str, markers: Tuple[set, set, str]) -> bool:
    """0.x 兼容：``(段落锚点集合, 页号集合, 原文)`` 形态的存在性判定。"""
    para_markers, page_markers, text = markers
    parsed = parse_ref(ref)
    kind = parsed["kind"]
    if kind == "paragraph":
        first = f"{parsed['source']}#{parsed['chapter']}-P{parsed['start']:04d}"
        last = f"{parsed['source']}#{parsed['chapter']}-P{parsed['end']:04d}"
        return first in para_markers and last in para_markers
    if kind == "page":
        return all(str(n) in page_markers for n in range(parsed["start"], parsed["end"] + 1))
    if kind == "section":
        return bool(parsed["heading"]) and parsed["heading"] in text
    return False


def iter_refs(value, path: str = "$") -> Iterator[Tuple[str, str]]:
    """遍历资产里所有 source_refs / basis_refs 字符串引用（带 JSON 路径）。"""
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key in REF_KEYS and isinstance(child, list):
                for ref in child:
                    if isinstance(ref, str):
                        yield child_path, ref
            else:
                yield from iter_refs(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_refs(child, f"{path}[{index}]")


def load_paragraphs(text: str) -> Tuple[Dict[str, str], Dict[str, List[str]]]:
    """0.x 兼容入口：``({ref: 段落文本}, {页号: [段落文本]})``。"""
    index = AnchorIndex.from_text(text)
    return dict(index.paragraphs), dict(index.pages)


def resolve_ref(ref: str, index: AnchorIndex) -> Optional[str]:
    return index.text(ref)


# ---------- 内部 ----------


_PARA_MARKER_RE = re.compile(r"^<!--\s*(S\d{3}#C\d{3}-P\d{4})\s*-->$")
_CHAPTER_MARKER_RE = re.compile(r"^<!--\s*(S\d{3}#C\d{3})\s*-->$")
_PAGE_RE = re.compile(
    r"^<!--\s*(?:Page|pages?|p\.|页码|页)\s*[:=#]?\s*"
    r"([\d,，、\s\-–—~]+)\s*-->$",
    re.IGNORECASE,
)


def _paragraph_marker_ref(line: str) -> Optional[str]:
    """段落标记行只接受单段锚点；区间不是标记。"""
    m = _PARA_MARKER_RE.match(line.strip())
    return m.group(1) if m else None


def _chapter_marker_ref(line: str) -> Optional[str]:
    m = _CHAPTER_MARKER_RE.match(line)
    return m.group(1) if m else None


def _page_annotation(line: str) -> List[int]:
    m = _PAGE_RE.match(line)
    if not m:
        return []
    pages: List[int] = []
    for part in re.split(r"[,，、]", m.group(1)):
        part = part.strip()
        if not part:
            continue
        bounds = re.split(r"[-–—~]", part)
        try:
            if len(bounds) == 1:
                values = [int(bounds[0])]
            else:
                start, end = int(bounds[0]), int(bounds[1])
                if end < start or end - start + 1 > 5000:
                    continue
                values = list(range(start, end + 1))
        except ValueError:
            continue
        for page in values:
            if page not in pages:
                pages.append(page)
    return pages
