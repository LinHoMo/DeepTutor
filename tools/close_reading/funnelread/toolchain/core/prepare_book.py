#!/usr/bin/env python3
"""Prepare books as traceable Markdown and parent/child JSONL chunks."""

from __future__ import annotations

import argparse
import json
import re
import sys
import warnings
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.blocks import (  # noqa: E402  引用与页标记语法的唯一定义
    PAGE_ANNOTATION_RE,  # noqa: F401  兼容出口：旧调用方仍从本模块取页标记正则
    format_paragraph_ref,
    has_page_markers as text_has_page_markers,
    parse_page_annotation,
)
from lib.asset_metrics import atomic_write_text, sha256_file, sha256_text  # noqa: E402  哈希/原子写唯一实现
from lib.structure import StructureMapError, load_structure_map, validate_structure_map  # noqa: E402

PARENT_TARGET = 4500
DUPLICATE_MIN_LENGTH = 20
CHILD_TARGET = 1200
SOURCE_ID_RE = re.compile(r"^S\d{3}$")
SUPPORTED_SUFFIXES = {".epub", ".txt", ".md", ".markdown", ".html", ".htm"}


class PreparationError(Exception):
    """An input or extraction error that can be shown directly to the user."""


class DependencyError(PreparationError):
    """A format-specific dependency is unavailable."""


@dataclass
class Paragraph:
    text: str
    pages: List[str] = field(default_factory=list)
    paragraph_id: str = ""


@dataclass
class Chapter:
    title: str
    level: int = 1
    paragraphs: List[Paragraph] = field(default_factory=list)
    pages: List[str] = field(default_factory=list)
    chapter_id: str = ""
    path: List[str] = field(default_factory=list)


@dataclass
class Extraction:
    title: str
    chapters: List[Chapter]
    extractor: str
    format: str
    warnings: List[str] = field(default_factory=list)
    details: Dict[str, str] = field(default_factory=dict)


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\u2028", "\n").replace("\u2029", "\n")


def normalize_encoding_label(encoding: str) -> str:
    return encoding.lower().replace("_", "-")


def _page_labels(line: str) -> List[str]:
    """整行页标记 → 页号字符串列表（区间已展开）。语法唯一来自 lib.blocks。"""
    return [str(page) for page in parse_page_annotation(line)]


def decode_text_bytes(data: bytes) -> Tuple[str, str]:
    """Decode text using BOMs, optional detection, then deterministic fallbacks."""
    bom_encodings = (
        (b"\x00\x00\xfe\xff", "utf-32"),
        (b"\xff\xfe\x00\x00", "utf-32"),
        (b"\xef\xbb\xbf", "utf-8-sig"),
        (b"\xff\xfe", "utf-16"),
        (b"\xfe\xff", "utf-16"),
    )
    for bom, encoding in bom_encodings:
        if data.startswith(bom):
            try:
                return normalize_newlines(data.decode(encoding, errors="strict")), encoding
            except UnicodeError:
                break

    try:
        from charset_normalizer import from_bytes
    except ImportError:
        from_bytes = None

    if from_bytes is not None:
        try:
            best = from_bytes(data).best()
            if best is not None and best.encoding:
                try:
                    label = normalize_encoding_label(best.encoding)
                    if label == "utf-8-sig" and not data.startswith(b"\xef\xbb\xbf"):
                        label = "utf-8"
                    return normalize_newlines(data.decode(best.encoding, errors="strict")), label
                except (LookupError, UnicodeError):
                    pass
        except Exception:
            # Detection is an optimization; strict fallback decoding remains authoritative.
            pass

    for encoding in ("utf-8", "gb18030", "big5"):
        try:
            return normalize_newlines(data.decode(encoding, errors="strict")), encoding
        except UnicodeError:
            continue
    raise PreparationError("无法识别文本编码；已尝试 BOM、charset_normalizer、UTF-8、GB18030 和 Big5。")


def parse_markdown(text: str, fallback_title: str = "正文") -> List[Chapter]:
    """Convert Markdown into chapters while retaining heading levels and page notes."""
    lines = normalize_newlines(text).split("\n")
    chapters: List[Chapter] = []
    current: Optional[Chapter] = None
    paragraph_lines: List[str] = []
    pending_pages: List[str] = []
    # 当前“有效页”：页标记只出现在换页处，紧随其后的小节标题和段落
    # 必须继承这一页，否则章节会丢掉页码归属（无法回溯原页）。
    page_in_effect: List[str] = []
    fence_character = ""
    fence_length = 0

    def ensure_current() -> Chapter:
        nonlocal current
        if current is None:
            current = Chapter(title=fallback_title or "正文", level=1)
            chapters.append(current)
        return current

    def flush_paragraph() -> None:
        nonlocal paragraph_lines, pending_pages
        if not paragraph_lines:
            return
        value = "\n".join(paragraph_lines).strip()
        paragraph_lines = []
        if value:
            pages = pending_pages or page_in_effect
            ensure_current().paragraphs.append(Paragraph(text=value, pages=list(pages)))
            pending_pages = []

    def add_heading(title: str, level: int, pages: List[str]) -> None:
        nonlocal current
        current = Chapter(title=title.strip() or "未命名章节", level=level, pages=list(pages or page_in_effect))
        chapters.append(current)

    for line in lines:
        if fence_character:
            paragraph_lines.append(line)
            closing = re.match(r"^\s{0,3}(`{3,}|~{3,})\s*$", line)
            if closing and closing.group(1)[0] == fence_character and len(closing.group(1)) >= fence_length:
                fence_character = ""
                fence_length = 0
            continue

        fence = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence:
            flush_paragraph()
            marker = fence.group(1)
            fence_character = marker[0]
            fence_length = len(marker)
            paragraph_lines.append(line)
            continue

        page_labels = _page_labels(line)
        if page_labels:
            flush_paragraph()
            pending_pages.extend(page_labels)
            page_in_effect = list(pending_pages)
            continue

        heading = re.match(r"^\s{0,3}(#{1,6})[ \t]+(.+?)\s*$", line)
        if heading:
            flush_paragraph()
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading.group(2))
            add_heading(title, len(heading.group(1)), pending_pages)
            pending_pages = []
            continue

        if re.match(r"^\s{0,3}(?:=+|-+)\s*$", line) and len(paragraph_lines) == 1 and paragraph_lines[0].strip():
            title = paragraph_lines[0].strip()
            paragraph_lines = []
            level = 1 if line.lstrip().startswith("=") else 2
            add_heading(title, level, pending_pages)
            pending_pages = []
            continue

        if not line.strip():
            flush_paragraph()
        else:
            paragraph_lines.append(line)

    flush_paragraph()
    tail_pages = pending_pages or page_in_effect
    if tail_pages and current is not None and not current.pages:
        current.pages.extend(tail_pages)
    if not chapters:
        chapters.append(Chapter(title=fallback_title or "正文", level=1))
    return chapters


def _text_heading_level(line: str) -> Optional[int]:
    value = line.strip()
    if not value or len(value) > 100 or re.search(r"[。！？!?；;]$", value):
        return None
    marker = r"[0-9零〇一二三四五六七八九十百千万两]+"
    if re.fullmatch(rf"第{marker}节(?:\s*[:：、.．\-—]?\s*.+)?", value):
        return 2
    if re.fullmatch(rf"第{marker}[章节卷部篇集](?:\s*[:：、.．\-—]?\s*.+)?", value):
        return 1
    if re.fullmatch(r"[零〇一二三四五六七八九十百千万两]+、.+", value):
        return 2
    if re.fullmatch(r"(?:楔子|序章|序言|前言|引子|尾声|后记|番外(?:\s*[:：、.．\-—]?\s*.+)?)", value):
        return 1
    if re.fullmatch(r"section\s+(?:\d+|[ivxlcdm]+)(?:\s+.*)?", value, re.IGNORECASE):
        return 2
    if re.fullmatch(r"chapter\s+(?:\d+|[ivxlcdm]+)(?:\s+.*)?", value, re.IGNORECASE):
        return 1
    return None


def parse_txt(text: str) -> List[Chapter]:
    """Rebuild common Chinese/Markdown chapter headings without dropping content."""
    converted: List[str] = []
    for line in normalize_newlines(text).split("\n"):
        if re.match(r"^\s{0,3}#{1,6}[ \t]+", line):
            converted.append(line)
            continue
        level = _text_heading_level(line)
        converted.append(f"{'#' * level} {line.strip()}" if level else line)
    return parse_markdown("\n".join(converted))


class StructuredHTMLParser(HTMLParser):
    """Small standard-library HTML extractor that preserves h1-h6 structure."""

    BREAK_MARKER = "\ue000"
    BLOCK_TAGS = {
        "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt",
        "figcaption", "figure", "footer", "header", "hr", "li", "main", "nav",
        "ol", "p", "pre", "section", "table", "tbody", "td", "tfoot", "th",
        "thead", "tr", "ul",
    }
    IGNORED_TAGS = {"script", "style", "noscript", "template"}
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, fallback_title: str = "正文") -> None:
        super().__init__(convert_charrefs=True)
        self.fallback_title = fallback_title
        self.chapters: List[Chapter] = []
        self.current: Optional[Chapter] = None
        self.parts: List[str] = []
        self.pending_pages: List[str] = []
        self.heading_parts: List[str] = []
        self.heading_level: Optional[int] = None
        self.heading_pages: List[str] = []
        self.ignored_depth = 0
        self.in_title = False
        self.title_parts: List[str] = []
        self.pre_depth = 0
        self.paragraph_pre = False

    @property
    def document_title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self.title_parts)).strip()

    def _ensure_current(self) -> Chapter:
        if self.current is None:
            self.current = Chapter(title=self.fallback_title or "正文", level=1)
            self.chapters.append(self.current)
        return self.current

    def _clean_parts(self, parts: List[str], pre: bool = False) -> str:
        value = normalize_newlines("".join(parts))
        if pre:
            return value.strip()
        value = re.sub(r"\s+", " ", value).strip()
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.split(self.BREAK_MARKER)]
        return "\n".join(lines).strip()

    def _flush(self) -> None:
        if not self.parts:
            return
        value = self._clean_parts(self.parts, self.paragraph_pre)
        self.parts = []
        self.paragraph_pre = False
        if value:
            self._ensure_current().paragraphs.append(Paragraph(text=value, pages=self.pending_pages))
            self.pending_pages = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        if self.ignored_depth:
            if tag not in self.VOID_TAGS:
                self.ignored_depth += 1
            return
        if tag in self.IGNORED_TAGS:
            self._flush()
            self.ignored_depth = 1
            return
        if tag == "title":
            self.in_title = True
            return
        heading = re.fullmatch(r"h([1-6])", tag)
        if heading:
            self._flush()
            self.heading_parts = []
            self.heading_level = int(heading.group(1))
            self.heading_pages = self.pending_pages
            self.pending_pages = []
            return
        if tag == "br":
            target = self.heading_parts if self.heading_level else self.parts
            target.append(self.BREAK_MARKER)
            return
        if tag == "img":
            alt = dict(attrs).get("alt")
            if alt:
                self.parts.append(alt)
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            if tag == "pre":
                self.pre_depth += 1
            elif tag == "li" and self.heading_level is None:
                self.parts.append("- ")

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in self.VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.ignored_depth:
            self.ignored_depth -= 1
            return
        if tag == "title":
            self.in_title = False
            return
        if re.fullmatch(r"h[1-6]", tag) and self.heading_level is not None:
            title = self._clean_parts(self.heading_parts)
            self.current = Chapter(
                title=title or "未命名章节",
                level=self.heading_level,
                pages=self.heading_pages,
            )
            self.chapters.append(self.current)
            self.heading_parts = []
            self.heading_level = None
            self.heading_pages = []
            return
        if tag in self.BLOCK_TAGS:
            self._flush()
            if tag == "pre" and self.pre_depth:
                self.pre_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.ignored_depth:
            return
        if self.in_title:
            self.title_parts.append(data)
            return
        if self.heading_level is not None:
            self.heading_parts.append(data)
            return
        if self.pre_depth and not self.parts:
            self.paragraph_pre = True
        self.parts.append(data)

    def handle_comment(self, data: str) -> None:
        labels = _page_labels(f"<!--{data}-->")
        if labels:
            self._flush()
            self.pending_pages.extend(labels)

    def finish(self) -> List[Chapter]:
        self._flush()
        if self.pending_pages:
            self._ensure_current().pages.extend(self.pending_pages)
            self.pending_pages = []
        if not self.chapters:
            self.chapters.append(Chapter(title=self.fallback_title or "正文", level=1))
        return self.chapters


def parse_html(text: str) -> Tuple[List[Chapter], str]:
    parser = StructuredHTMLParser()
    parser.feed(text)
    parser.close()
    return parser.finish(), parser.document_title


IMAGE_MD_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")


def substitute_image_text(markdown: str, image_text_map: Dict[str, str]) -> tuple[str, int]:
    """把 EPUB 中以图片承载的字符（如分数 ½¼⅛）按已核对的映射恢复为文本。

    映射键为图片文件名（basename），值为替代文本；只替换命中映射的图片，
    其余图片原样保留。替代是确定性可复现的，映射与替换数写入 manifest。
    """
    count = 0

    def repl(match: "re.Match") -> str:
        nonlocal count
        key = match.group(1).rsplit("/", 1)[-1]
        if key in image_text_map:
            count += 1
            return image_text_map[key]
        return match.group(0)

    return IMAGE_MD_RE.sub(repl, markdown), count


def extract_epub(path: Path, image_text_map: Optional[Dict[str, str]] = None) -> Extraction:
    try:
        import ebooklib
        from bs4 import BeautifulSoup
        from ebooklib import epub
        import html2text
    except ImportError as exc:
        raise DependencyError(
            "EPUB 提取需要 ebooklib、beautifulsoup4 和 html2text；"
            "请先安装：pip install ebooklib beautifulsoup4 html2text"
        ) from exc

    try:
        book = epub.read_epub(str(path), options={"ignore_ncx": True})
    except Exception as exc:
        raise PreparationError(f"无法读取 EPUB：{exc}") from exc

    title = ""
    try:
        metadata = book.get_metadata("DC", "title")
        if metadata and metadata[0]:
            title = str(metadata[0][0]).strip()
        if not title:
            title = path.stem
    except Exception:
        title = path.stem

    chapters: List[Chapter] = []
    image_substitutions = 0
    for entry in book.spine:
        idref = entry[0] if isinstance(entry, (tuple, list)) else entry
        item = book.get_item_with_id(idref)
        if item is None:
            raise PreparationError(f"EPUB spine 引用了不存在的项目：{idref}")
        if item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue
        content = item.get_content()
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*looks like you're using an HTML parser.*")
            try:
                soup = BeautifulSoup(content, "lxml")
            except Exception:
                soup = BeautifulSoup(content, "html.parser")
        for unwanted in soup(["script", "style"]):
            unwanted.decompose()
        converter = html2text.HTML2Text()
        converter.body_width = 0
        converter.ignore_links = False
        converter.ignore_images = False
        converter.ignore_emphasis = False
        converter.unicode_snob = True
        markdown = converter.handle(soup.decode())
        if image_text_map:
            markdown, n = substitute_image_text(markdown, image_text_map)
            image_substitutions += n
        item_title = item.get_name() or "正文"
        if soup.title and soup.title.get_text(strip=True):
            item_title = soup.title.get_text(" ", strip=True)
        else:
            item_title = readable_epub_title(item_title, has_chapters=bool(chapters))
        chapters.extend(parse_markdown(markdown, fallback_title=item_title))

    if not chapters:
        chapters = [Chapter(title="正文", level=1)]
    details: Dict[str, str] = {}
    if image_text_map:
        details["image_text_substitutions"] = str(image_substitutions)
    return Extraction(
        title=title,
        chapters=chapters,
        extractor="ebooklib+beautifulsoup4+html2text",
        format="epub",
        details=details,
    )


def readable_epub_title(item_name: str, has_chapters: bool) -> str:
    """EPUB 内部文件名不是标题：`Text/cover.xhtml` 不能直接当章节名给读者看。"""
    name = item_name.strip()
    lowered = name.lower()
    looks_like_file = "/" in name or lowered.endswith((".xhtml", ".html", ".htm", ".xml"))
    if not looks_like_file:
        return name or ("未命名章节" if has_chapters else "正文")
    stem = lowered.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    if "cover" in stem:
        return "封面"
    if not has_chapters:
        return "封面" if stem in {"cover", "title"} else "正文"
    return "未命名章节"


def extract_book(path: Path, image_text_map: Optional[Dict[str, str]] = None) -> Extraction:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        raise PreparationError(
            "不支持直接解析 PDF；请先用运行环境中的 PDF 提取能力将 PDF 转为 Markdown（.md），再运行本脚本。"
        )
    if suffix not in SUPPORTED_SUFFIXES:
        supported = "、".join(sorted(SUPPORTED_SUFFIXES))
        raise PreparationError(f"不支持的输入格式 {suffix or '(无扩展名)'}；支持：{supported}。PDF 需先提取为 Markdown。")
    if not path.is_file():
        raise PreparationError(f"输入文件不存在或不是普通文件：{path}")

    if suffix == ".epub":
        return extract_epub(path, image_text_map=image_text_map)

    data = path.read_bytes()
    text, encoding = decode_text_bytes(data)
    if suffix == ".txt":
        return Extraction(path.stem, parse_txt(text), "txt", "txt", details={"encoding": encoding})
    if suffix in {".md", ".markdown"}:
        return Extraction(
            path.stem,
            parse_markdown(text, fallback_title=path.stem or "正文"),
            "markdown",
            "markdown",
            details={"encoding": encoding},
        )

    chapters, html_title = parse_html(text)
    return Extraction(
        html_title or path.stem,
        chapters,
        "html.parser",
        "html",
        details={"encoding": encoding},
    )


def assign_identifiers(chapters: Sequence[Chapter]) -> None:
    stack: List[tuple] = []
    for chapter_index, chapter in enumerate(chapters, 1):
        chapter.chapter_id = f"C{chapter_index:03d}"
        chapter.level = min(6, max(1, chapter.level))
        # 标题链：级跳（## 直接到 ####）时按最近的小级别祖先继承，不能断链
        while stack and stack[-1][0] >= chapter.level:
            stack.pop()
        stack.append((chapter.level, chapter.title))
        chapter.path = [item[1] for item in stack]
        for paragraph_index, paragraph in enumerate(chapter.paragraphs, 1):
            paragraph.paragraph_id = f"P{paragraph_index:04d}"


def paragraph_ref(source_id: str, chapter: Chapter, paragraph: Paragraph) -> str:
    # 引用语法只在 lib.blocks 定义，避免下游解析器和生成器各写一份。
    return format_paragraph_ref(source_id, chapter.chapter_id, int(paragraph.paragraph_id[1:]))


def _split_long_paragraph(text: str, target: int) -> List[str]:
    if len(text) <= target:
        return [text]
    pieces: List[str] = []
    remaining = text
    while len(remaining) > target:
        window = remaining[:target]
        boundaries: List[int] = []
        pattern = re.compile(
            r"(?:[。！？!?；;]+[”’\"'）)】》」』]*\s*|(?<=[A-Za-z])\.\s+|\n+)"
        )
        for match in pattern.finditer(window):
            boundaries.append(match.end())
        cut = 0
        if boundaries and boundaries[-1] >= max(1, int(target * 0.35)):
            cut = boundaries[-1]
        else:
            whitespace = max(window.rfind(" "), window.rfind("\t"))
            if whitespace >= max(1, int(target * 0.35)):
                cut = whitespace + 1
        if cut <= 0:
            cut = target
        pieces.append(remaining[:cut])
        remaining = remaining[cut:]
    if remaining:
        pieces.append(remaining)
    return pieces


def chunk_chapters(chapters: Sequence[Chapter], source_id: str, target: int, kind: str) -> List[Dict]:
    if target <= 0:
        raise ValueError("Chunk target must be positive")
    chunks: List[Dict] = []
    current_text = ""
    current_refs: List[str] = []
    current_pages: List[str] = []
    current_last_ref = ""
    current_section_path: List[str] = []

    for chapter in chapters:
        def flush() -> None:
            nonlocal current_text, current_refs, current_pages, current_last_ref, current_section_path
            if not current_text:
                return
            sequence = len(chunks) + 1
            chunks.append(
                {
                    "source_id": source_id,
                    "chunk_id": f"{source_id}-{kind}-{sequence:06d}",
                    "sequence": sequence,
                    "chapter_id": chapter.chapter_id,
                    "chapter_title": chapter.title,
                    "section_path": list(current_section_path) or [chapter.title],
                    "section_path_text": " > ".join(current_section_path or [chapter.title]),
                    "text": current_text,
                    "char_count": len(current_text),
                    "source_refs": current_refs,
                    "pages": current_pages,
                }
            )
            current_text = ""
            current_refs = []
            current_pages = []
            current_last_ref = ""
            current_section_path = []

        current_pages = list(chapter.pages)
        for paragraph in chapter.paragraphs:
            if not paragraph.text:
                continue
            ref = paragraph_ref(source_id, chapter, paragraph)
            for piece in _split_long_paragraph(paragraph.text, target):
                separator = ""
                if current_text and current_last_ref != ref:
                    separator = "\n\n"
                if current_text and len(current_text) + len(separator) + len(piece) > target:
                    flush()
                    separator = ""
                if not current_text:
                    current_section_path = list(chapter.path or [chapter.title])
                current_text += separator + piece
                if ref not in current_refs:
                    current_refs.append(ref)
                for page in paragraph.pages:
                    if page not in current_pages:
                        current_pages.append(page)
                current_last_ref = ref
        flush()
    return chunks


def _parent_coverage(chapters: Sequence[Chapter], parents: Sequence[Dict]) -> bool:
    by_chapter: Dict[str, List[Dict]] = {}
    for chunk in parents:
        by_chapter.setdefault(chunk["chapter_id"], []).append(chunk)
    for chapter in chapters:
        expected = "\n\n".join(paragraph.text for paragraph in chapter.paragraphs if paragraph.text)
        actual = ""
        previous: Optional[Dict] = None
        for chunk in by_chapter.get(chapter.chapter_id, []):
            if previous is not None:
                if previous["source_refs"][-1] != chunk["source_refs"][0]:
                    actual += "\n\n"
            actual += chunk["text"]
            previous = chunk
        if actual != expected:
            return False
    return True


def has_page_markers(path: Path) -> bool:
    """输入里是否可能出现页标记：PDF 视为有页码概念，文本层按实际标记判断。

    文本层判定与 `verify_refs`/`lib.blocks` 共用同一套页标记语法
    （`Page N` / `page: N` / `pages: 12-14` / `页码`），不再只认大写 `Page N`。
    """
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return True
    if suffix in {".md", ".markdown", ".txt", ".html", ".htm"}:
        try:
            raw = path.read_bytes()
        except OSError:
            return False
        # 页标记是 ASCII，按 UTF-8 容错解码即可；不能用 strict，否则 GB18030 文本直接抛异常
        return text_has_page_markers(raw.decode("utf-8", "ignore"))
    return False


def build_quality(source_id: str, chapters: Sequence[Chapter], parents: Sequence[Dict], paginated: bool = True) -> Dict:
    paragraphs = [(chapter, paragraph) for chapter in chapters for paragraph in chapter.paragraphs]
    nonempty = [(chapter, paragraph) for chapter, paragraph in paragraphs if paragraph.text.strip()]
    empty_chapters = [
        f"{source_id}#{chapter.chapter_id}"
        for chapter in chapters
        if not any(paragraph.text.strip() for paragraph in chapter.paragraphs)
    ]

    replacement_count = 0
    replacement_refs: List[str] = []
    for chapter in chapters:
        title_count = chapter.title.count("\ufffd")
        if title_count:
            replacement_count += title_count
            replacement_refs.append(f"{source_id}#{chapter.chapter_id}")
        for paragraph in chapter.paragraphs:
            count = paragraph.text.count("\ufffd")
            if count:
                replacement_count += count
                replacement_refs.append(paragraph_ref(source_id, chapter, paragraph))

    occurrences: Dict[str, List[str]] = {}
    for chapter, paragraph in nonempty:
        normalized = re.sub(r"\s+", " ", paragraph.text).strip()
        # 短对白（“是的。”“好的。”）和短标题天然会重复，不算解析缺陷；
        # 只对达到句段长度的段落做重复检测，避免假阳性。
        if len(normalized) < DUPLICATE_MIN_LENGTH:
            continue
        occurrences.setdefault(normalized, []).append(paragraph_ref(source_id, chapter, paragraph))
    duplicate_groups = [
        {"occurrences": len(refs), "source_refs": refs}
        for refs in occurrences.values()
        if len(refs) > 1
    ]
    duplicate_count = sum(group["occurrences"] - 1 for group in duplicate_groups)
    duplicate_ratio = duplicate_count / len(nonempty) if nonempty else 0.0
    coverage = _parent_coverage(chapters, parents)
    missing_content = not nonempty
    # 有正文却没有任何页码标记的章节：结论可定位到段落，但无法回溯原页，
    # 属于必须披露的元数据缺口，不能默默留空。
    #
    # 这里曾经写成 `has_any_pages and ...`：全书页标记都丢了（has_any_pages=False）
    # 时反而一个都不报，等于"页号全丢"被当成"没有缺页号的章节"。现在分三档披露：
    # complete / partial / none，`none` 是最坏情况，必须让门禁拦下。
    if not paginated:
        # EPUB/TXT 没有物理页码，页归属概念不适用：不报"缺页码"，也不阻断交付
        chapters_without_pages = []
        page_attribution = "not_applicable"
    else:
        # HTML page comments can attach to individual paragraphs after a heading.
        missing_pages = [not (chapter.pages or paragraph.pages) for chapter, paragraph in nonempty]
        chapters_without_pages = list(dict.fromkeys(
            chapter.chapter_id for chapter, paragraph in nonempty if not (chapter.pages or paragraph.pages)
        ))
        if not chapters_without_pages:
            page_attribution = "complete"
        elif all(missing_pages):
            page_attribution = "none"
        else:
            page_attribution = "partial"

    if missing_content:
        status = "insufficient"
    elif empty_chapters or chapters_without_pages or replacement_count or duplicate_count or not coverage:
        status = "warning"
    else:
        status = "ok"
    return {
        "source_id": source_id,
        "status": status,
        "missing_content": missing_content,
        "empty_chapters": empty_chapters,
        "chapters_without_pages": chapters_without_pages,
        "page_attribution": page_attribution,
        "replacement_character_count": replacement_count,
        "replacement_character_refs": replacement_refs,
        "duplicate_paragraph_count": duplicate_count,
        "duplicate_paragraph_ratio": round(duplicate_ratio, 6),
        "duplicate_paragraph_groups": duplicate_groups,
        "parent_coverage_complete": coverage,
    }


def render_content(source_id: str, chapters: Sequence[Chapter]) -> str:
    output: List[str] = []
    for chapter in chapters:
        output.append(f"<!-- {source_id}#{chapter.chapter_id} -->")
        if chapter.pages:
            output.append(f"<!-- pages: {', '.join(chapter.pages)} -->")
        output.append(f"{'#' * chapter.level} {chapter.title}")
        output.append("")
        for paragraph in chapter.paragraphs:
            output.append(f"<!-- {paragraph_ref(source_id, chapter, paragraph)} -->")
            if paragraph.pages:
                output.append(f"<!-- pages: {', '.join(paragraph.pages)} -->")
            output.append(paragraph.text)
            output.append("")
    return "\n".join(output).rstrip() + "\n"


def _write_json(path: Path, value: Dict) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _write_jsonl(path: Path, rows: Sequence[Dict]) -> None:
    atomic_write_text(path, "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows))


def apply_structure_map(extraction: Extraction, structure_map: Dict, source_id: str) -> List[Dict]:
    """Rebuild chapters from an explicit, contiguous paragraph map.

    This is the only place where model-proposed structure can enter the text
    pipeline. It cannot create or reorder paragraphs: it only groups the
    paragraphs that deterministic parsing already produced.
    """
    paragraphs = [paragraph for chapter in extraction.chapters for paragraph in chapter.paragraphs]
    try:
        sections = validate_structure_map(structure_map, len(paragraphs), source_id)
    except StructureMapError as exc:
        raise PreparationError(str(exc)) from exc

    rebuilt: List[Chapter] = []
    cursor = 0
    for section in sections:
        selected = paragraphs[cursor : section["paragraph_end"]]
        cursor = section["paragraph_end"]
        pages: List[str] = []
        for paragraph in selected:
            for page in paragraph.pages:
                if page not in pages:
                    pages.append(page)
        rebuilt.append(
            Chapter(
                title=section["title"],
                level=section["level"],
                paragraphs=list(selected),
                pages=pages,
            )
        )
    extraction.warnings.append(
        "章节结构来自模型提议的 section map，非原文标题；已校验段序连续、无跳段、无重叠。"
    )
    extraction.details["structure_origin"] = "model_section_map"
    extraction.chapters = rebuilt
    return sections



def prepare_book(
    input_path: Path,
    output_dir: Path,
    source_id: str,
    title: Optional[str] = None,
    origin: Optional[Path] = None,
    source_path: Optional[str] = None,
    source_pages: Optional[int] = None,
    extraction_report: Optional[Dict] = None,
    structure_map: Optional[Dict] = None,
    structure_map_source: Optional[str] = None,
    image_text_map: Optional[Dict[str, str]] = None,
) -> Dict:
    if not SOURCE_ID_RE.fullmatch(source_id):
        raise PreparationError("source-id 必须采用 S 加三位数字的格式，例如 S001。")
    input_path = Path(input_path)
    output_dir = Path(output_dir)
    extraction = extract_book(input_path, image_text_map=image_text_map)
    applied_sections: Optional[List[Dict]] = None
    if structure_map is not None:
        applied_sections = apply_structure_map(extraction, structure_map, source_id)
    assign_identifiers(extraction.chapters)
    parents = chunk_chapters(extraction.chapters, source_id, PARENT_TARGET, "PA")
    children = chunk_chapters(extraction.chapters, source_id, CHILD_TARGET, "CH")
    quality = build_quality(source_id, extraction.chapters, parents, paginated=has_page_markers(input_path))
    if not quality["parent_coverage_complete"]:
        raise PreparationError("内部校验失败：父块未完整覆盖规范化正文，未写出结果。")

    warnings = list(extraction.warnings)
    # 无标题纯文本只能按单章处理；把限制写进 manifest，避免读者误以为章节层级已被识别。
    if input_path.suffix.lower() in (".md", ".markdown", ".txt", ".text") and len(extraction.chapters) == 1:
        try:
            raw_text = input_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raw_text = ""
        if not any(re.match(r"^\s{0,3}#{1,6}\s", line) for line in raw_text.splitlines()):
            warnings.append("未发现标题层级，按单章处理；章内主题需在精读阶段归纳，不虚构章节。")
    if quality["missing_content"]:
        warnings.append("未提取到正文内容。")
    if quality["empty_chapters"]:
        warnings.append(f"发现 {len(quality['empty_chapters'])} 个空章节。")
    if quality["replacement_character_count"]:
        warnings.append(f"发现 {quality['replacement_character_count']} 个 Unicode 替换字符。")
    if quality["duplicate_paragraph_count"]:
        warnings.append(f"发现 {quality['duplicate_paragraph_count']} 个重复段落（不含首次出现）。")
    if quality["chapters_without_pages"]:
        warnings.append(
            f"发现 {len(quality['chapters_without_pages'])} 个有正文但缺页码归属的章节：{', '.join(quality['chapters_without_pages'])}。"
        )
    if quality.get("page_attribution") == "none":
        warnings.append("全书没有任何页标记：所有章节都无法回原页核对，必须先补页号再引用页码。")

    # 原始书与喂入分块的文件往往不是同一个：扫描 PDF 先经 OCR 变成 Markdown。
    # origin 记录真实原件及其哈希，重建时才不会把中间文件当成来源。
    provenance = {}
    if origin is not None:
        origin_path = Path(origin)
        if origin_path.is_file():
            provenance = {
                "original_filename": origin_path.name,
                "source_sha256": sha256_file(origin_path),
                "source_bytes": origin_path.stat().st_size,
            }
    else:
        # 纯文本/EPUB 直接喂入时，输入文件本身就是可核对的来源；不能因为没传
        # --origin 就让 manifest 缺 source_sha256（否则 standard 门禁会误判）。
        provenance = {
            "original_filename": input_path.name,
            "source_sha256": sha256_file(input_path),
            "source_bytes": input_path.stat().st_size,
            "source_kind": "input_file",
        }
    if source_pages is not None:
        provenance["source_pages"] = source_pages
    if source_path:
        provenance["source_path"] = source_path

    paragraph_count = sum(len(chapter.paragraphs) for chapter in extraction.chapters)
    character_count = sum(len(paragraph.text) for chapter in extraction.chapters for paragraph in chapter.paragraphs)
    structure_manifest = None
    if applied_sections is not None and structure_map is not None:
        canonical = json.dumps(structure_map, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        structure_manifest = {
            "origin": "model_section_map",
            "source": structure_map_source or "structure-map.json",
            "schema_version": structure_map.get("schema_version"),
            "strategy": structure_map.get("strategy"),
            "sha256": sha256_text(canonical),
            "section_count": len(applied_sections),
            "coverage_complete": True,
        }
    manifest = {
        "schema_version": "1.0",
        "source_id": source_id,
        "source": input_path.name,
        "source_location": "ingested file fed to the chunker; use source_path for the original book",
        "title": title if title is not None and title.strip() else extraction.title,
        "format": extraction.format,
        "extractor": extraction.extractor,
        "details": extraction.details,
        "statistics": {
            "chapter_count": len(extraction.chapters),
            "paragraph_count": paragraph_count,
            "character_count": character_count,
            "parent_chunk_count": len(parents),
            "child_chunk_count": len(children),
        },
        "status": "insufficient" if quality["missing_content"] else "complete",
        "quality_status": quality["status"],
        "warnings": warnings,
        "files": ["manifest.json", "content.md", "parents.jsonl", "children.jsonl", "quality.json"],
    }

    manifest.update(provenance)
    if structure_manifest is not None:
        manifest["structure"] = structure_manifest

    # 正文层是怎么产生的，必须跟 manifest 走：
    # 没有这段记录时，扫描书的来源链退化成"只知道中间文件名"。
    if extraction_report:
        manifest["extraction"] = extraction_report
        backend = extraction_report.get("backend") or "unknown"
        manifest["extractor"] = extraction_report.get("tool") or backend
        if origin is not None:
            manifest["format"] = Path(origin).suffix.lstrip(".").lower() or manifest["format"]
        manifest["ingested_format"] = extraction.format
    elif extraction.format == "epub":
        epub_params: Dict = {}
        epub_note = "EPUB 由 prepare_book 内置解析器按 spine 顺序读取，可逐字节复现。"
        if image_text_map:
            epub_params["image_text_map"] = image_text_map
            epub_params["image_text_substitutions"] = int(extraction.details.get("image_text_substitutions", "0"))
            epub_note += " 分数等图片字符按已核对的 image_text_map 恢复为文本（确定性可复现）。"
        manifest["extraction"] = {
            "backend": "epub",
            "tool": extraction.extractor,
            "params": epub_params,
            "note": epub_note,
        }
    elif extraction.format in {"markdown", "md", "txt", "text", "html", "htm"}:
        # 纯文本输入不经过任何 OCR/版面模型，来源就是输入文件本身。
        manifest["extraction"] = {
            "backend": "text",
            "tool": extraction.extractor,
            "params": {},
            "note": "纯文本/HTML 由 prepare_book 直接解析，未经过 OCR 或版面模型。",
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    # 五产物逐个原子替换；manifest 最后写——它是"这套产物已完整"的入口凭证，
    # 中途崩溃时读者/门禁看到的仍是上一版完整产物，而不是半套新数据。
    atomic_write_text(output_dir / "content.md", render_content(source_id, extraction.chapters))
    _write_jsonl(output_dir / "parents.jsonl", parents)
    _write_jsonl(output_dir / "children.jsonl", children)
    _write_json(output_dir / "quality.json", quality)
    _write_json(output_dir / "manifest.json", manifest)
    return manifest


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="将书籍标准化为可追溯的 Markdown、父子块和质量报告。")
    parser.add_argument("input", type=Path, help="输入文件：EPUB、TXT、Markdown 或 HTML")
    parser.add_argument("output_dir", type=Path, help="输出目录")
    parser.add_argument("--source-id", required=True, help="稳定来源编号，例如 S001")
    parser.add_argument("--title", help="自定义标题；不提供时使用 EPUB/HTML 元数据或文件名")
    parser.add_argument("--origin", type=Path, help="原始书籍文件；用于在 manifest 记录源文件名、字节数与 SHA256")
    parser.add_argument("--source-path", help="原始书籍在结果目录内的相对路径，例如 sources/S002-xxx.pdf")
    parser.add_argument("--source-pages", type=int, help="原始扫描件页数，仅 PDF 类来源需要")
    parser.add_argument("--extraction-report", type=Path, help="extract_pdf.py 产出的 provenance JSON；写入 manifest.extraction")
    parser.add_argument("--structure-map", type=Path, help="模型提议的章节结构 JSON；必须连续覆盖全部段落，写入 manifest.structure")
    parser.add_argument("--image-text-map", type=Path, help="EPUB 图片字符恢复映射 JSON（键为图片文件名，值为替代文本，如分数 1/2）；写入 manifest.extraction.params")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    extraction_data = None
    if args.extraction_report:
        if not args.extraction_report.is_file():
            print(f"错误：extraction report 不存在：{args.extraction_report}", file=sys.stderr)
            return 2
        extraction_data = json.loads(args.extraction_report.read_text(encoding="utf-8"))
    structure_data = None
    if args.structure_map:
        try:
            structure_data = load_structure_map(args.structure_map)
        except StructureMapError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
    try:
        manifest = prepare_book(
            args.input,
            args.output_dir,
            args.source_id,
            args.title,
            origin=args.origin,
            source_path=args.source_path,
            source_pages=args.source_pages,
            extraction_report=extraction_data,
            structure_map=structure_data,
            structure_map_source=args.structure_map.name if args.structure_map else None,
            image_text_map=json.loads(args.image_text_map.read_text(encoding="utf-8")) if args.image_text_map else None,
        )
    except (PreparationError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(
        f"已生成 {args.output_dir}：{manifest['statistics']['chapter_count']} 章，"
        f"{manifest['statistics']['parent_chunk_count']} 个父块，"
        f"{manifest['statistics']['child_chunk_count']} 个子块。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
