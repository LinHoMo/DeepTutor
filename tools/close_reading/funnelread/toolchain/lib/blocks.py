"""FunnelRead 的 Markdown 块/页解析，唯一定义来源。

历史教训：`prepare_book.py`、`verify_evidence.py`、`strip_footer_noise.py`
各自实现了一份段落解析，语义一旦分叉就会出"看起来都能跑、结论互相矛盾"的错：

- 页标记 `<!-- pages: 12 -->` 被当成边界，把当前段落引用清成 None，正文全丢；
- 章节标记 `<!-- S002#C004 -->` 不被当成边界，后继章节标题**覆盖**上一段正文。

因此这里集中定义：
- 引用语法 `Sxxx#Cxxx-Pxxxx`（生成与解析）与引用存在性判定（`ref_exists`）；
- **页标记的唯一解析入口** `parse_page_annotation`：`Page N` / `page: N` /
  `pages: 12-14` / `页码 12` 四种写法都接受，区间展开为页集合；
  `prepare_book.has_page_markers`、`verify_refs.build_markers` 与 `iter_blocks`
  共用它，避免"一处认得、另一处丢弃"的假缺失；
- 页归属模型：`<!-- Page N -->` 边界标记宣告"下一页开始"，`split_pages`/`tail_page`
  据此反推段尾文字的页号；页注（`pages:` 等）则直接声明其后正文所属页。
"""

from __future__ import annotations

import re
import sys as _sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

for _parent in Path(__file__).resolve().parents:
    if (_parent / "funnelread" / "core" / "ident.py").is_file():
        if str(_parent) not in _sys.path:
            _sys.path.insert(0, str(_parent))
        break
from funnelread.core.ident import PAGE_REF, PARA_REF, SECTION_REF  # noqa: E402

SOURCE_ID = r"S\d{3}"
CHAPTER_ID = r"C\d{3}"
PARAGRAPH_ID = r"P\d{4}"

PARAGRAPH_REF_RE = re.compile(rf"^(?P<source>{SOURCE_ID})#(?P<chapter>{CHAPTER_ID})-(?P<paragraph>{PARAGRAPH_ID})$")
PARAGRAPH_MARKER_RE = re.compile(rf"^<!--\s*(?P<ref>{SOURCE_ID}#{CHAPTER_ID}-{PARAGRAPH_ID})\s*-->$")
# 换页边界标记：只有大写 `Page N` 这一种形式承担"下一页开始"的切段语义。
PAGE_MARKER_RE = re.compile(r"^<!--\s*Page\s+(?P<page>\d+)\s*-->$")
# 页标记/页注的统一语法（大小写不敏感）：Page 12 / page: 12 / pages: 12-14 /
# 页码 12 / 页 12 / p. 12；支持逗号列表与 -–—~ 区间。
PAGE_ANNOTATION_RE = re.compile(
    r"^<!--\s*(?:Page|pages?|p\.|页码|页)\s*[:=#]?\s*"
    r"(?P<pages>\d+(?:\s*[-–—~]\s*\d+)?(?:\s*[,，、]\s*\d+(?:\s*[-–—~]\s*\d+)?)*)\s*-->$",
    re.IGNORECASE,
)
# 兼容旧名：原先只认 `pages:` 一种写法，现在等价于统一入口。
PAGES_NOTE_RE = PAGE_ANNOTATION_RE
# 行内（非整行）页标记：全文扫描用，语义与整行版一致。
PAGE_ANNOTATION_FIND_RE = re.compile(
    r"<!--\s*(?:Page|pages?|p\.|页码|页)\s*[:=#]?\s*"
    r"(\d+(?:\s*[-–—~]\s*\d+)?(?:\s*[,，、]\s*\d+(?:\s*[-–—~]\s*\d+)?)*)\s*-->",
    re.IGNORECASE,
)
CHAPTER_MARKER_RE = re.compile(rf"^<!--\s*(?P<source>{SOURCE_ID})#(?P<chapter>{CHAPTER_ID})\s*-->$")
COMMENT_RE = re.compile(r"^<!--.*-->$")
# 只收段落锚点（含 -Pxxxx）。章标记 Sxxx#Cxxx 不是段落，混进集合会让
# "锚点集合"与 core.AnchorIndex 不一致，也掩盖真正缺失的段落标记。
PARAGRAPH_MARKER_FIND_RE = re.compile(
    rf"<!--\s*({SOURCE_ID}#{CHAPTER_ID}-{PARAGRAPH_ID})\s*-->"
)

# 引用存在性判定用的三种引用形式（与 output-schema.json 的 patterns 对齐）。
# 唯一实现在 funnelread.core.ident；此处只做再导出，避免两处各写一遍正则。
REF_KEYS = {"source_refs", "basis_refs"}
# 区间展开的上限：防止 `pages: 1-999999` 这类坏标记把内存吃光。
MAX_PAGE_SPAN = 5000


def format_paragraph_ref(source_id: str, chapter_id: str, paragraph_index: int) -> str:
    """生成 `S002#C004-P0001`。段落编号按章内顺序，从 1 开始。"""
    return f"{source_id}#{chapter_id}-P{paragraph_index:04d}"


def parse_paragraph_ref(ref: str) -> Optional[Tuple[str, str, int]]:
    match = PARAGRAPH_REF_RE.match(ref.strip())
    if not match:
        return None
    return match.group("source"), match.group("chapter"), int(match.group("paragraph")[1:])


def _expand_pages(value: str) -> List[int]:
    pages: List[int] = []
    for part in re.split(r"[,，、]", value):
        part = part.strip()
        if not part:
            continue
        bounds = re.split(r"[-–—~]", part)
        if len(bounds) == 1:
            values = [int(bounds[0])]
        else:
            start, end = int(bounds[0]), int(bounds[1])
            if end < start or end - start + 1 > MAX_PAGE_SPAN:
                continue
            values = list(range(start, end + 1))
        for page in values:
            if page not in pages:
                pages.append(page)
    return pages


def parse_page_annotation(line: str) -> List[int]:
    """整行页标记解析的唯一入口：命中返回页号列表（区间展开、去重、保持顺序）。

    接受 `<!-- Page 12 -->`、`<!-- page: 12 -->`、`<!-- pages: 12-14 -->`、
    `<!-- 页码 12 -->`、`<!-- p. 12 -->`；非页标记返回 []。
    倒序区间（`14-12`）与超长区间视为坏标记，跳过该段而不是静默展开。
    """
    match = PAGE_ANNOTATION_RE.match(line.strip())
    return _expand_pages(match.group("pages")) if match else []


def parse_pages_note(line: str) -> List[int]:
    """旧名保留：等价于 `parse_page_annotation`（页注不再只认 `pages:`）。"""
    return parse_page_annotation(line)


def has_page_markers(text: str) -> bool:
    """文本里是否出现任何可识别的页标记（四种写法一视同仁，允许行内出现）。"""
    return PAGE_ANNOTATION_FIND_RE.search(text) is not None


def page_marker_pages(text: str) -> List[int]:
    """全文声明过的页号集合（去重、按出现顺序；行内标记也计入）。"""
    pages: List[int] = []
    for match in PAGE_ANNOTATION_FIND_RE.finditer(text):
        for page in _expand_pages(match.group(1)):
            if page not in pages:
                pages.append(page)
    return pages


@dataclass
class PageSegment:
    """一段文本及其所属页。

    marker 是该段末尾（或开头）出现的 `<!-- Page N -->` 原文，prefix 段为 ""。
    page 为 -1 表示"第一个页标记之前"的前缀，具体页号要用 tail_page() 反推。
    """

    marker: str
    page: int
    body: str


@dataclass
class Block:
    kind: str  # chapter | paragraph | page | preamble
    text: str
    ref: str = ""
    pages: List[int] = field(default_factory=list)


def split_pages(text: str) -> List[PageSegment]:
    """按 `<!-- Page N -->` 切段。标记宣告下一页，故标记之后的 body 属于该页。"""
    parts = _PAGE_SPLIT_RE.split(text)
    segments: List[PageSegment] = []
    if parts and parts[0]:
        segments.append(PageSegment(marker="", page=-1, body=parts[0]))
    for index in range(1, len(parts), 2):
        marker = parts[index]
        body = parts[index + 1] if index + 1 < len(parts) else ""
        page = int(PAGE_MARKER_RE.match(marker).group("page"))
        segments.append(PageSegment(marker=marker, page=page, body=body))
    return segments


_PAGE_SPLIT_RE = re.compile(r"(<!--\s*Page\s+\d+\s*-->)")


def _split_keep_markers(text: str) -> List[str]:
    return _PAGE_SPLIT_RE.split(text)


def tail_page(segments: List[PageSegment], index: int) -> int:
    """段尾文字所属页号 = 下一个标记页号 − 1；无后继标记时取自身页号。"""
    if index + 1 < len(segments):
        candidate = segments[index + 1].page
        if candidate > 0:
            return candidate - 1
    current = segments[index].page
    return current if current > 0 else 0


def iter_blocks(text: str) -> Iterator[Block]:
    """按注释行切块，产出 chapter / paragraph / 其他（标题、正文散块）。"""
    buffer: List[str] = []
    current_ref = ""
    current_pages: List[int] = []
    pending_pages: List[int] = []

    def flush() -> Optional[Block]:
        nonlocal buffer
        value = "\n".join(buffer).strip()
        buffer = []
        if not value:
            return None
        return Block(kind="paragraph" if current_ref else "preamble", text=value, ref=current_ref, pages=list(current_pages))

    for line in text.splitlines():
        stripped = line.strip()
        if not COMMENT_RE.match(stripped):
            buffer.append(line)
            continue
        block = flush()
        if block:
            yield block
        paragraph = PARAGRAPH_MARKER_RE.match(stripped)
        chapter = CHAPTER_MARKER_RE.match(stripped)
        pages = parse_pages_note(stripped)
        if paragraph:
            current_ref = paragraph.group("ref")
            current_pages = list(pending_pages)
        elif chapter:
            current_ref = ""
            current_pages = []
        elif pages:
            # 页注不改变当前段引用：它常常紧跟在段标记后面。
            pending_pages = pages
            current_pages = list(pending_pages)

    block = flush()
    if block:
        yield block


def load_paragraphs(text: str) -> Tuple[Dict[str, str], Dict[str, List[str]]]:
    """返回 ({ref: 段落文本}, {页号: [该页段落文本]})。"""
    paragraphs: Dict[str, str] = {}
    by_page: Dict[str, List[str]] = {}
    for block in iter_blocks(text):
        if block.kind != "paragraph":
            continue
        paragraphs[block.ref] = block.text
        for page in block.pages:
            by_page.setdefault(str(page), []).append(block.text)
    return paragraphs, by_page


def iter_refs(value, path="$"):
    """遍历资产里所有 `source_refs` / `basis_refs` 字符串引用（带 JSON 路径）。"""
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


def build_markers(text: str) -> Tuple[Set[str], Set[str], str]:
    """返回 (段落/章节标记集合, 页号集合, 原文)。页号走统一页标记解析。"""
    paragraph_markers = set(PARAGRAPH_MARKER_FIND_RE.findall(text))
    page_markers = {str(page) for page in page_marker_pages(text)}
    return paragraph_markers, page_markers, text


def ref_exists(ref: str, markers: Tuple[Set[str], Set[str], str]) -> bool:
    """引用是否能在正文层定位：段落区间、页号区间、节标题三种形式。"""
    paragraph_markers, page_markers, text = markers
    match = PARA_REF.match(ref)
    if match:
        sid, chapter, start, end = match.groups()
        sid = "S" + sid
        end = end or start
        first = f"{sid}#C{chapter}-P{start}"
        last = f"{sid}#C{chapter}-P{end}"
        if first not in paragraph_markers or last not in paragraph_markers:
            return False
        return int(end) >= int(start)
    match = PAGE_REF.match(ref)
    if match:
        start, end = match.group(2), match.group(3)
        end = end or start
        return all(str(n) in page_markers for n in range(int(start), int(end) + 1))
    match = SECTION_REF.match(ref)
    if match:
        heading = match.group(2).strip()
        return bool(heading) and heading in text
    return False
