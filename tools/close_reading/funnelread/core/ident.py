"""稳定标识与锚点：``Sxxx`` / ``Cxxx`` / ``Pxxxx`` 与三种合法引用形式。

这是整个体系唯一允许出现 ``Sxxx#Cxxx-Pxxxx`` 字面量语义的地方。
输出契约 ``references/output-schema.json`` 的 ``patterns`` 与本模块保持一致；
两处不一致时以 ``tests/test_ident_vs_schema.py`` 拦截。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SOURCE_ID_RE = re.compile(r"^S\d{3}$")
CHAPTER_ID_RE = re.compile(r"^C\d{3}$")
PARAGRAPH_ID_RE = re.compile(r"^P\d{4}$")

# 三种合法引用（与 output-schema.json patterns 对齐）：
#   Sxxx#Cxxx-Pxxxx            章内段落
#   Sxxx#Cxxx-Pxxxx[-~]Pxxxx   章内段落区间（起止都必须存在）
#   Sxxx#p.N[-M]               PDF 物理页
#   Sxxx#section:<章节名>       章节锚点
PARA_REF_RE = re.compile(
    r"^(?P<source>S\d{3})#(?P<chapter>C\d{3})-(?P<start>P\d{4})"
    r"(?:(?P<sep>[-~])(?P<end>P\d{4}))?$"
)
PAGE_REF_RE = re.compile(r"^(?P<source>S\d{3})#p\.(?P<start>\d+)(?:-(?P<end>\d+))?$")
SECTION_REF_RE = re.compile(r"^(?P<source>S\d{3})#section:(?P<heading>.+)$")

SOURCE_ID = r"S\d{3}"
CHAPTER_ID = r"C\d{3}"
PARAGRAPH_ID = r"P\d{4}"
PARAGRAPH_REF_RE_STRICT = re.compile(r"^(?P<source>S\d{3})#(?P<chapter>C\d{3})-(?P<p>P\d{4})$")

# 位置分组兼容版（group 1=来源数字, 2=章数字, 3=段数字, 4=区间终点数字）。
# 与 0.x `lib.blocks` 的历史用法逐字一致；lib 与 toolchain 一律从这里取，
# 不再各写一遍。
PARA_REF = re.compile(r"^S(\d{3})#C(\d{3})-P(\d{4})(?:[-~]P(\d{4}))?$")
PAGE_REF = re.compile(r"^S(\d{3})#p\.(\d+)(?:-(\d+))?$")
SECTION_REF = re.compile(r"^S(\d{3})#section:(.+)$")


@dataclass(frozen=True, slots=True)
class SourceId:
    """书籍/文本来源标识，如 ``S001``。"""

    value: str

    def __post_init__(self) -> None:
        if not SOURCE_ID_RE.match(self.value):
            raise ValueError(f"invalid source id: {self.value!r}")

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


@dataclass(frozen=True, slots=True)
class ChapterId:
    """章标识 ``Cxxx``（相对某个 SourceId 而存在）。"""

    value: str

    def __post_init__(self) -> None:
        if not CHAPTER_ID_RE.match(self.value):
            raise ValueError(f"invalid chapter id: {self.value!r}")

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


@dataclass(frozen=True, slots=True)
class BlockId:
    """完整段落锚点 ``Sxxx#Cxxx-Pxxxx``。"""

    source: str
    chapter: str
    paragraph: int

    def __str__(self) -> str:
        return f"{self.source}#{self.chapter}-P{self.paragraph:04d}"

    @classmethod
    def parse(cls, text: str) -> "BlockId":
        m = re.match(r"S(\d{3})#C(\d{3})-P(\d{4})", text.strip())
        if not m:
            raise ValueError(f"not a paragraph anchor: {text!r}")
        return cls("S" + m.group(1), "C" + m.group(2), int(m.group(3)))


def format_paragraph_ref(source_id: str, chapter_id: str, paragraph_index: int) -> str:
    """生成 ``S002#C004-P0001``。段落编号按章内顺序，从 1 开始。"""
    return f"{source_id}#{chapter_id}-P{paragraph_index:04d}"


def parse_ref(ref: str) -> dict:
    """把引用解析成结构化 dict；非法引用返回 ``{"kind": "invalid"}``。

    返回键：
    - paragraph: ``{"kind","source","chapter","start","end"}``
    - page:      ``{"kind","source","start","end"}``
    - section:   ``{"kind","source","heading"}``
    - invalid:   ``{"kind"}``
    """
    ref = ref.strip()
    m = PARA_REF_RE.match(ref)
    if m:
        start = int(m.group("start")[1:])
        end = int(m.group("end")[1:]) if m.group("end") else start
        return {
            "kind": "paragraph",
            "source": m.group("source"),
            "chapter": m.group("chapter"),
            "start": start,
            "end": end,
        }
    m = PAGE_REF_RE.match(ref)
    if m:
        start = int(m.group("start"))
        end = int(m.group("end")) if m.group("end") else start
        return {"kind": "page", "source": m.group("source"), "start": start, "end": end}
    m = SECTION_REF_RE.match(ref)
    if m:
        return {"kind": "section", "source": m.group("source"), "heading": m.group("heading").strip()}
    return {"kind": "invalid"}


def is_valid_ref(ref: str) -> bool:
    return parse_ref(ref)["kind"] != "invalid"
