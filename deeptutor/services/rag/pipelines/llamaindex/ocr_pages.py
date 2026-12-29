"""Recover local OCR page boundaries from the authorized Markdown for one search."""

from __future__ import annotations

from bisect import bisect_right
from pathlib import Path
import re
from typing import Any

from deeptutor.services.rag.source_visuals import source_file

_SUFFIXES = ("（OCR文字版）.md", "（逐页文字版）.md")
_MARKER = re.compile(r"^(?:<!-- page ([0-9]+) -->|## 第 ([0-9]+) 页)[ \t]*$", re.MULTILINE)


def _read_pages(path: Path) -> tuple[str, list[int], list[int]] | None:
    # Match FileTypeRouter's UTF-8 BOM and universal-newline handling. Keep
    # offsets in the full document, including the preface and empty pages.
    raw = path.read_text(encoding="utf-8-sig")
    starts = []
    ends = []
    style = None
    for number, match in enumerate(_MARKER.finditer(raw), 1):
        if style is None:
            style = match.lastindex
        if match.lastindex != style or int(match[1] or match[2]) != number:
            return None
        if starts:
            ends.append(match.start())
        starts.append(match.end())
    if not starts:
        return None
    ends.append(len(raw))
    return raw, starts, ends


def _fragments(node: Any, raw: str, starts: list[int], ends: list[int]) -> list[tuple[int, str]]:
    text = node.text
    start = getattr(node, "start_char_idx", None)
    end = getattr(node, "end_char_idx", None)
    if start is None and end is None:
        # Legacy nodes lacking offsets must occur exactly once, even allowing overlaps.
        start = raw.find(text)
        if start < 0 or raw.find(text, start + 1) >= 0:
            return []
        end = start + len(text)
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        return []
    if raw[start:end] != text:
        return []
    parts = []
    for index in range(bisect_right(ends, start), len(starts)):
        if starts[index] >= end:
            break
        body = raw[max(start, starts[index]) : min(end, ends[index])].strip()
        if body:
            parts.append((index + 1, body))
    return parts


class OcrPageSources:
    """Cache only hit documents, never sharing file contents between requests."""

    def __init__(self, raw_root: Path, document_keys: list[str] | None):
        self.root = raw_root.absolute()
        self.keys = None if document_keys is None else {k.replace("\\", "/") for k in document_keys}
        self.documents: dict[str, tuple[str, list[int], list[int]] | None] = {}

    def split(self, node: Any, source: dict[str, Any], query: str) -> list[dict[str, Any]]:
        meta = node.metadata or {}
        path = meta.get("file_path")
        if not isinstance(path, str) or not path.endswith(_SUFFIXES) or not node.text.strip():
            return [source]
        native_keys = (
            "page",
            "page_label",
            "page_index",
            "visual_asset_id",
            "source_schema_version",
        )
        if any(k in meta for k in native_keys):
            return [source]
        try:
            # Reject foreign paths lexically before touching the filesystem.
            relative = Path(path).relative_to(self.root)
            key = relative.as_posix()
            if self.root.name != "raw" or ".." in relative.parts or ":" in key:
                return [source]
            if self.keys is not None and key not in self.keys:
                return [source]
            if meta.get("file_name", relative.name) != relative.name:
                return [source]
            if meta.get("document_key", key) != key:
                return [source]
            if key not in self.documents:
                target = source_file(self.root.parent, key)
                expected = self.root.parent.resolve(strict=True) / "raw" / relative
                if target.resolve(strict=True) != expected:
                    return [source]
                self.documents[key] = _read_pages(target)
        except (OSError, ValueError, RuntimeError):
            return [source]

        # Scoped tool calls compare the raw-relative document key. This is a
        # text citation, never a PDF SourceRef or a page-index catalog entry.
        document = self.documents[key]
        source = {**source, "document_key": key}
        if not document:
            return [source]
        parts = _fragments(node, *document)
        # Keep all intersected pages, presenting verbatim matches first.
        if query:
            parts.sort(key=lambda pair: query not in pair[1])
        rows = []
        chunk_id = source["chunk_id"]
        before = min(60, max(0, 200 - len(query)))
        for page, body in parts:
            # Keep a literal query visible even beyond the old 200-char prefix.
            position = body.find(query) if query else -1
            offset = max(0, min(position - before, len(body) - 200))
            rows.append(
                {
                    **source,
                    "content": body[offset : offset + 200],
                    "page": page,
                    "chunk_id": f"{chunk_id}-page-{page}" if len(parts) > 1 else chunk_id,
                }
            )
        return rows or [source]
