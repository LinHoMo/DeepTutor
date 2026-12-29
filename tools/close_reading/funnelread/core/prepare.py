"""定界：把纯文本（md/txt）切成章、段，赋稳定锚点，写出提取层。

输出与 0.x 提取层格式**逐字段兼容**（``content.md`` / ``parents.jsonl`` /
``children.jsonl`` / ``manifest.json`` / ``quality.json``），因此旧资产可以原样解析，
新资产也可以被旧门禁读取——这是迁移期不回头的保证。

确定性：同样的输入字节永远产出同样的锚点与文件（不读时钟、不用随机 ID）。
无标题长文本默认单章并在 manifest 警告；可传入 ``structure_map``
（``[{heading, start_paragraph, end_paragraph}]``，覆盖全部段落、连续不重叠）
做语义切章，但**只重新分组、不改写正文**。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from funnelread.core.ident import format_paragraph_ref
from funnelread.core.store import sha256_bytes

PARENT_TARGET_CHARS = 4500
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_CHAPTER_MARKER = "<!-- {sid}#{cid} -->"
_PARA_MARKER = "<!-- {sid}#{cid}-P{pid:04d} -->"


@dataclass
class Paragraph:
    text: str
    index: int  # 章内序号，从 1 开始


@dataclass
class Chapter:
    chapter_id: str
    heading: str
    paragraphs: List[Paragraph] = field(default_factory=list)

    def char_count(self) -> int:
        return sum(len(p.text) for p in self.paragraphs)


@dataclass
class PreparedBook:
    source_id: str
    title: str
    chapters: List[Chapter]
    warnings: List[str] = field(default_factory=list)
    structure_origin: str = "headings"  # headings | structure_map | single

    def paragraph_count(self) -> int:
        return sum(len(c.paragraphs) for c in self.chapters)

    def char_count(self) -> int:
        return sum(c.char_count() for c in self.chapters)

    def chapter_texts(self) -> Dict[str, List[Tuple[str, str]]]:
        """``{chapter_id: [(anchor_ref, text), ...]}`` —— 引擎切批的输入。"""
        return {
            c.chapter_id: [(format_paragraph_ref(self.source_id, c.chapter_id, p.index), p.text)
                          for p in c.paragraphs]
            for c in self.chapters
        }

    def anchored_text(self, chapter_id: str) -> str:
        """带锚点标记的单章原文（交给阅读执行体的形态）。"""
        for chapter in self.chapters:
            if chapter.chapter_id != chapter_id:
                continue
            lines = [_CHAPTER_MARKER.format(sid=self.source_id, cid=chapter.chapter_id),
                     f"# {chapter.heading}", ""]
            for p in chapter.paragraphs:
                lines.append(_PARA_MARKER.format(sid=self.source_id, cid=chapter.chapter_id, pid=p.index))
                lines.append(p.text)
                lines.append("")
            return "\n".join(lines)
        raise KeyError(chapter_id)


def parse_text(text: str, title: str, source_id: str, *,
               structure_map: Optional[List[dict]] = None) -> PreparedBook:
    """解析纯文本。有标题按标题切章；无标题单章或按 structure_map 切章。"""
    warnings: List[str] = []
    flat = _flatten_paragraphs(text)
    chapters: List[Chapter] = []
    if structure_map:
        chapters = _apply_structure_map(flat, source_id, structure_map, warnings)
        origin = "structure_map"
    else:
        chapters = _by_headings(text, source_id)
        origin = "headings"
        if len(chapters) <= 1:
            # 无标题：整篇作为单章
            chapters = [Chapter(chapter_id="C001", heading=title or "正文",
                               paragraphs=[Paragraph(text=t, index=i + 1) for i, t in enumerate(flat)])]
            origin = "single"
            if flat:
                warnings.append("未识别到标题层级，整篇按单章处理；可用 structure_map 做语义切章。")
    if not any(c.paragraphs for c in chapters):
        chapters = [Chapter(chapter_id="C001", heading=title or "正文", paragraphs=[])]
        warnings.append("输入无正文段落。")
    # 过滤空章（只保留有正文的章），并重新编号保证连续
    chapters = [c for c in chapters if c.paragraphs]
    for i, chapter in enumerate(chapters, start=1):
        chapter.chapter_id = f"C{i:03d}"
        for j, p in enumerate(chapter.paragraphs, start=1):
            p.index = j
    return PreparedBook(source_id=source_id, title=title, chapters=chapters,
                        warnings=warnings, structure_origin=origin)


_CHAPTER_MARK_RE = re.compile(r"^<!--\s*(S\d{3})#(C\d{3})\s*-->$")
_PARA_MARK_RE = re.compile(r"^<!--\s*(S\d{3})#(C\d{3})-(P\d{4})\s*-->$")


def from_markers(content: str, source_id: str, title: str) -> PreparedBook:
    """按 content.md 的**权威标记**重建章节结构，锚点逐字沿用，绝不重新编号。

    为什么必须这样：按标题重新推导会丢章（S002 有 151 章标记，其中部分章无独立
    标题行，重新推导只剩 143 章），也会让段落编号与既有资产引用错位。
    提取层的标记是唯一真源，重建只读取、不推断。
    """
    chapters: List[Chapter] = []
    by_id: Dict[str, Chapter] = {}
    current: Optional[Chapter] = None
    current_ref_index: Optional[int] = None
    buffer: List[str] = []

    def flush() -> None:
        nonlocal buffer, current_ref_index
        body = "\n".join(buffer).strip()
        buffer = []
        if current is not None and current_ref_index is not None and body:
            current.paragraphs.append(Paragraph(text=body, index=current_ref_index))
        current_ref_index = None

    for line in content.splitlines():
        stripped = line.strip()
        chapter_mark = _CHAPTER_MARK_RE.match(stripped)
        para_mark = _PARA_MARK_RE.match(stripped)
        if chapter_mark:
            flush()
            cid = chapter_mark.group(2)
            current = by_id.get(cid)
            if current is None:
                current = Chapter(chapter_id=cid, heading=cid)
                by_id[cid] = current
                chapters.append(current)
            continue
        if para_mark:
            flush()
            cid = para_mark.group(2)
            current = by_id.get(cid)
            if current is None:
                current = Chapter(chapter_id=cid, heading=cid)
                by_id[cid] = current
                chapters.append(current)
            current_ref_index = int(para_mark.group(3)[1:])
            continue
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue  # 页注等其他标记：不是正文
        heading = _HEADING_RE.match(stripped)
        if heading and current is not None and current_ref_index is None and current.heading == current.chapter_id:
            current.heading = heading.group(2).strip()
            continue
        if not stripped:
            if current_ref_index is not None:
                flush()
            continue
        buffer.append(line)
    flush()
    return PreparedBook(source_id=source_id, title=title,
                        chapters=[c for c in chapters if c.paragraphs],
                        structure_origin="markers")


def _flatten_paragraphs(text: str) -> List[str]:
    """按空行切段；去掉 markdown 标题行与注释标记行。"""
    paragraphs: List[str] = []
    buffer: List[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if buffer:
                paragraphs.append("\n".join(buffer).strip())
                buffer = []
            continue
        if _HEADING_RE.match(stripped) or (stripped.startswith("<!--") and stripped.endswith("-->")):
            if buffer:
                paragraphs.append("\n".join(buffer).strip())
                buffer = []
            continue
        buffer.append(line)
    if buffer:
        paragraphs.append("\n".join(buffer).strip())
    return [p for p in paragraphs if p]


def _by_headings(text: str, source_id: str) -> List[Chapter]:
    chapters: List[Chapter] = []
    current: Optional[Chapter] = None
    buffer: List[str] = []

    def flush() -> None:
        nonlocal buffer, current
        if current is None or not buffer:
            buffer = []
            return
        body = "\n".join(buffer).strip()
        buffer = []
        if body:
            current.paragraphs.append(Paragraph(text=body, index=len(current.paragraphs) + 1))

    for line in text.splitlines():
        stripped = line.strip()
        # 锚点/页标记等注释行不是正文：跳过，避免重建时多出"前言"章
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue
        m = _HEADING_RE.match(stripped)
        if m:
            flush()
            current = Chapter(chapter_id=f"C{len(chapters) + 1:03d}", heading=m.group(2).strip())
            chapters.append(current)
            continue
        if current is None:
            # 第一个标题之前的前言：归入一个「前言」章
            current = Chapter(chapter_id=f"C{len(chapters) + 1:03d}", heading="前言")
            chapters.append(current)
        if not stripped:
            flush()
        else:
            buffer.append(line)
    flush()
    return [c for c in chapters if c.paragraphs]


def _apply_structure_map(paragraphs: List[str], source_id: str,
                         structure_map: List[dict], warnings: List[str]) -> List[Chapter]:
    total = len(paragraphs)
    chapters: List[Chapter] = []
    covered = 0
    for i, section in enumerate(structure_map, start=1):
        start = int(section.get("start_paragraph", covered + 1))
        end = int(section.get("end_paragraph", total))
        if start != covered + 1:
            warnings.append(f"structure_map 第 {i} 节起点 {start} 与已覆盖 {covered} 不连续")
        if end < start - 1 or end > total:
            warnings.append(f"structure_map 第 {i} 节区间 [{start},{end}] 越界（总段数 {total}）")
            end = min(end, total)
        body = paragraphs[start - 1:end]
        chapters.append(Chapter(
            chapter_id=f"C{i:03d}",
            heading=str(section.get("heading", f"第 {i} 节")),
            paragraphs=[Paragraph(text=t, index=j + 1) for j, t in enumerate(body)],
        ))
        covered = end
    if covered < total:
        warnings.append(f"structure_map 只覆盖 {covered}/{total} 段，余下段落归入末章")
        if chapters:
            rest = paragraphs[covered:]
            chapters[-1].paragraphs.extend(
                Paragraph(text=t, index=len(chapters[-1].paragraphs) + 1) for t in rest)
    return [c for c in chapters if c.paragraphs]


def write_extracted(book: PreparedBook, out_dir: str | Path, *,
                   source_sha256: str = "", source_name: str = "", source_bytes: int = 0,
                   backend: str = "text") -> Path:
    """写出提取层（content/parents/children/manifest/quality）。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # content.md：章标记 + 标题 + 段标记 + 原文
    content_lines: List[str] = []
    for chapter in book.chapters:
        content_lines.append(_CHAPTER_MARKER.format(sid=book.source_id, cid=chapter.chapter_id))
        content_lines.append(f"# {chapter.heading}")
        content_lines.append("")
        for p in chapter.paragraphs:
            content_lines.append(_PARA_MARKER.format(sid=book.source_id, cid=chapter.chapter_id, pid=p.index))
            content_lines.append(p.text)
            content_lines.append("")
    content = "\n".join(content_lines)
    (out_dir / "content.md").write_text(content, encoding="utf-8")

    # parents.jsonl：按目标字数切父块（章内切，不跨章）
    parents: List[dict] = []
    seq = 1
    for chapter in book.chapters:
        chunks = _split_parents(book, chapter)
        for chunk in chunks:
            parents.append({
                "source_id": book.source_id,
                "chunk_id": f"{book.source_id}-PA-{seq:06d}",
                "sequence": seq,
                "chapter_id": chapter.chapter_id,
                "chapter_title": chapter.heading,
                "section_path": [chapter.heading],
                "section_path_text": chapter.heading,
                "text": chunk["text"],
                "char_count": len(chunk["text"]),
                "source_refs": chunk["refs"],
                "pages": [],
            })
            seq += 1
    _write_jsonl(out_dir / "parents.jsonl", parents)

    # children.jsonl：每章一条
    children = []
    for i, chapter in enumerate(book.chapters, start=1):
        children.append({
            "source_id": book.source_id,
            "chunk_id": f"{book.source_id}-CH-{i:06d}",
            "sequence": i,
            "chapter_id": chapter.chapter_id,
            "chapter_title": chapter.heading,
            "section_path": [chapter.heading],
            "section_path_text": chapter.heading,
            "text": "\n\n".join(p.text for p in chapter.paragraphs),
            "char_count": chapter.char_count(),
            "source_refs": [format_paragraph_ref(book.source_id, chapter.chapter_id, p.index)
                            for p in chapter.paragraphs],
            "pages": [],
        })
    _write_jsonl(out_dir / "children.jsonl", children)

    # quality.json
    empty = [c.chapter_id for c in book.chapters if not c.paragraphs]
    quality = {
        "source_id": book.source_id,
        "status": "ok",
        "missing_content": book.paragraph_count() == 0,
        "empty_chapters": empty,
        "chapters_without_pages": [],
        "page_attribution": "not_applicable",
        "replacement_character_count": content.count("\ufffd"),
        "replacement_character_refs": [],
        "duplicate_paragraph_count": _duplicate_count(book),
        "duplicate_paragraph_ratio": _duplicate_ratio(book),
        "duplicate_paragraph_groups": [],
        "parent_coverage_complete": True,
    }
    (out_dir / "quality.json").write_text(json.dumps(quality, ensure_ascii=False, indent=2), encoding="utf-8")

    # manifest.json（最后写 = 完整性凭证）
    manifest = {
        "schema_version": "1.0",
        "source_id": book.source_id,
        "source": source_name,
        "source_location": "ingested file fed to the chunker; use source_path for the original book",
        "title": book.title,
        "format": "markdown",
        "extractor": "markdown",
        "details": {"encoding": "utf-8", "structure_origin": book.structure_origin},
        "statistics": {
            "chapter_count": len(book.chapters),
            "paragraph_count": book.paragraph_count(),
            "character_count": book.char_count(),
            "parent_chunk_count": len(parents),
            "child_chunk_count": len(children),
        },
        "status": "complete",
        "quality_status": "ok",
        "warnings": book.warnings,
        "files": ["manifest.json", "content.md", "parents.jsonl", "children.jsonl", "quality.json"],
        "source_sha256": source_sha256 or sha256_bytes(content.encode("utf-8")),
        "source_bytes": source_bytes or len(content.encode("utf-8")),
        "source_kind": "input_file",
        "extraction": {"backend": backend, "tool": "markdown", "params": {},
                       "note": "纯文本由 v2 内核直接定界，未经过 OCR 或版面模型。"},
    }
    if book.structure_origin == "structure_map":
        manifest["structure"] = {
            "origin": "structure_map",
            "schema_version": "1.0",
            "strategy": "semantic",
            "section_count": len(book.chapters),
            "coverage_complete": not any("覆盖" in w for w in book.warnings),
        }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_dir


def _split_parents(book: PreparedBook, chapter: Chapter) -> List[dict]:
    """章内按目标字数切父块；段落不拆开。"""
    chunks: List[dict] = []
    current_text: List[str] = []
    current_refs: List[str] = []
    current_len = 0
    for p in chapter.paragraphs:
        ref = format_paragraph_ref(book.source_id, chapter.chapter_id, p.index)
        if current_text and current_len + len(p.text) > PARENT_TARGET_CHARS:
            chunks.append({"text": "\n\n".join(current_text), "refs": current_refs})
            current_text, current_refs, current_len = [], [], 0
        current_text.append(p.text)
        current_refs.append(ref)
        current_len += len(p.text)
    if current_text:
        chunks.append({"text": "\n\n".join(current_text), "refs": current_refs})
    return chunks


def _write_jsonl(path: Path, records: List[dict]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _duplicate_count(book: PreparedBook) -> int:
    seen: Dict[str, int] = {}
    for chapter in book.chapters:
        for p in chapter.paragraphs:
            seen[p.text] = seen.get(p.text, 0) + 1
    return sum(count - 1 for count in seen.values() if count > 1)


def _duplicate_ratio(book: PreparedBook) -> float:
    total = book.paragraph_count()
    dupes = _duplicate_count(book)
    return round(dupes / total, 4) if total else 0.0
