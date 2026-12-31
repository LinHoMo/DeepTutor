"""Turn reading annotations into durable Notebook and Mastery sources."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
import re
from typing import Any, Sequence

from deeptutor.reading.catalog_store import ReadingCatalogStore
from deeptutor.reading.models import ReadingError
from deeptutor.reading.store import ReadingStore


@dataclass(frozen=True, slots=True)
class OrganizedReadingNotes:
    workspace_id: str
    title: str
    markdown: str
    annotation_count: int
    material_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "title": self.title,
            "markdown": self.markdown,
            "annotation_count": self.annotation_count,
            "material_ids": list(self.material_ids),
        }


def organize_workspace_notes(
    workspace_id: str,
    *,
    material_ids: Sequence[str] = (),
    catalog: ReadingCatalogStore | None = None,
    reading_store: ReadingStore | None = None,
) -> OrganizedReadingNotes:
    catalog = catalog or ReadingCatalogStore()
    reading_store = reading_store or ReadingStore(catalog.root)
    workspace = catalog.get_workspace(workspace_id)
    if workspace is None:
        raise ReadingError(f"reading workspace {workspace_id!r} not found")
    allowed = {tab.material.material_id for tab in workspace.tabs}
    selected = list(dict.fromkeys(material_ids)) if material_ids else list(allowed)
    if any(material_id not in allowed for material_id in selected):
        raise ReadingError("note source does not belong to this reading workspace")

    tabs_by_id = {tab.material.material_id: tab for tab in workspace.tabs}
    lines = [f"# {workspace.title}", "", "Organized from Immersive Reading."]
    annotation_count = 0
    for material_id in selected:
        tab = tabs_by_id[material_id]
        lines.extend(("", f"## {tab.material.title}"))
        annotations = reading_store.annotations(material_id)
        if not annotations:
            lines.extend(("", "_No highlights or notes captured yet._"))
            continue
        outline = reading_store.outline(material_id)
        headings = {entry.locator: entry.title for entry in outline}
        current_locator = 0
        for annotation in annotations:
            annotation_count += 1
            if annotation.locator != current_locator:
                current_locator = annotation.locator
                label = (
                    headings.get(current_locator)
                    or f"{reading_store.manifest(material_id).unit.title()} {current_locator}"
                )
                lines.extend(("", f"### {label}"))
            if annotation.quote:
                lines.extend(("", f"> {annotation.quote.strip()}"))
            if annotation.note:
                lines.extend(("", annotation.note.strip()))
            lines.append(
                f"_Source: {tab.material.title}, locator {annotation.locator}; "
                f"annotation `{annotation.annotation_id}`_"
            )
    return OrganizedReadingNotes(
        workspace_id=workspace_id,
        title=workspace.title,
        markdown="\n".join(lines).strip() + "\n",
        annotation_count=annotation_count,
        material_ids=tuple(selected),
    )


def send_workspace_to_notebook(
    workspace_id: str,
    notebook_ids: Sequence[str],
    *,
    material_ids: Sequence[str] = (),
    title: str = "",
    summary: str = "",
    catalog: ReadingCatalogStore | None = None,
    reading_store: ReadingStore | None = None,
    notebook_manager=None,
) -> dict[str, Any]:
    notes = organize_workspace_notes(
        workspace_id,
        material_ids=material_ids,
        catalog=catalog,
        reading_store=reading_store,
    )
    if not notebook_ids:
        raise ReadingError("choose at least one notebook")
    if notebook_manager is None:
        from deeptutor.services.notebook import notebook_manager
    result = notebook_manager.add_record(
        notebook_ids=list(notebook_ids),
        record_type="reading",
        title=(title or notes.title).strip(),
        summary=summary.strip(),
        user_query="Organize my Immersive Reading notes",
        output=notes.markdown,
        metadata={
            "reading_workspace_id": workspace_id,
            "reading_material_ids": list(notes.material_ids),
            "annotation_count": notes.annotation_count,
        },
    )
    if not result.get("added_to_notebooks"):
        raise ReadingError("none of the selected notebooks exists")
    return {**result, "notes": notes.to_dict()}


MAX_MASTERY_MATERIALS = 100
_PLACEHOLDER = re.compile(
    r"\[(?:图片|image)\s+\d+(?:\s*:\s*[^\]\n]+)?\]|（图版或空白页，见原书）|（本页 OCR 未识别出文字）",
    re.I,
)
_TOC_LINE = re.compile(r"[.．…·]{3,}\s*(\d{1,5})\s*$")
_CHAPTER = re.compile(r"第\s*[一二三四五六七八九十百零〇\d]+\s*[讲章篇]|chapter\s+\d+\b", re.I)


def _printed_chapters(read: Callable[[int], str], count: int) -> dict[int, str]:
    """Accept a printed contents offset only when body page numbers corroborate it."""
    entries = {}
    offsets = Counter()
    for locator in range(1, min(count, 24) + 1):
        lines = read(locator).strip().splitlines()
        if not lines:
            continue
        for line in lines:
            match = _TOC_LINE.search(line)
            if match and _CHAPTER.match(line.lstrip()):
                entries[int(match[1])] = line[: match.start()].strip()
        if entries and not any(_TOC_LINE.search(line) for line in lines):
            for edge in {lines[0].strip(), lines[-1].strip()}:
                if re.fullmatch(r"[0-9]{1,5}", edge):
                    offsets[locator - int(edge)] += 1
    if len(entries) < 2 or not offsets:
        return {}
    offset, votes = offsets.most_common(1)[0]
    if votes < 2 or list(offsets.values()).count(votes) != 1:
        return {}
    chapters = {page + offset: title for page, title in entries.items()}
    if min(chapters) < 1 or max(chapters) > count:
        return {}
    return chapters


def _spread(locators: Sequence[int], size: int) -> list[int]:
    if len(locators) <= size:
        return list(locators)
    if size == 1:
        return [locators[0]]
    return [locators[round(i * (len(locators) - 1) / (size - 1))] for i in range(size)]


def _planning_excerpt(store: ReadingStore, material_id: str, budget: int) -> str:
    manifest = store.manifest(material_id)
    count = manifest.unit_count

    @lru_cache(maxsize=32)
    def read(locator: int) -> str:
        return store.unit_text(material_id, locator)

    chapters = {
        entry.locator: entry.title
        for entry in store.outline(material_id)
        if not entry.synthesised
        and entry.level == 1
        and 1 <= entry.locator <= count
        and not re.fullmatch(r"第\s*\d+\s*[-–—至]\s*\d+\s*页", entry.title.strip())
    }
    if count < 1:
        raise ReadingError(f"{manifest.title}: no readable units. Extract text or run OCR first.")
    if len(chapters) < 2 and manifest.unit == "page":
        chapters = _printed_chapters(read, count)

    # Bound random reads even on a long scanned book. Keep the last chapter in scope.
    slots = max(1, min(32, budget // 54))
    if len(chapters) >= 2:
        starts = sorted(chapters)
        ends = dict(zip(starts, [*starts[1:], count + 1], strict=True))
        targets = _spread(starts, slots)
    else:
        targets = _spread(range(1, count + 1), slots)
        ends = dict(zip(targets, [*targets[1:], count + 1], strict=True))

    samples = []
    gaps = []
    for start in targets:
        stop = ends[start]
        candidates = list(range(start, min(start + 3, stop)))
        candidates.extend(_spread(range(start + 3, stop), 3))
        for locator in candidates:
            lines = _PLACEHOLDER.sub(" ", read(locator)).strip().splitlines()
            if manifest.unit == "page":
                lines = [line for line in lines if not _TOC_LINE.search(line)]
                if lines and lines[0].strip().isdigit():
                    lines.pop(0)
            text = " ".join(" ".join(lines).split())
            if not text or text.replace(" ", "").lower() in {"目录", "contents", "tableofcontents"}:
                continue
            title = chapters.get(start, "").strip()
            label = f"[{manifest.unit} {locator}] "
            samples.append((label, title, text))
            break
        else:
            gaps.append(str(start))
    if not samples:
        raise ReadingError(f"{manifest.title}: no readable samples. Extract text or run OCR first.")

    header = ""
    if gaps:
        header = f"[No text sampled at {manifest.unit}: {', '.join(gaps)}]\n"
    remaining = budget - len(header) - len(samples) + 1
    chunks = []
    for index, (label, title, text) in enumerate(samples):
        available = remaining // (len(samples) - index) - len(label)
        if available < 1:
            raise ReadingError("The reading excerpt limit is too small for source labels.")
        if title and not text.startswith(title) and available >= 20:
            text = f"{title[: min(80, available // 3)]} — {text}"
        chunk = label + text[:available]
        chunks.append(chunk)
        remaining -= len(chunk)
    return header + "\n".join(chunks)


def mastery_source_records(
    workspace_id: str,
    *,
    material_ids: Sequence[str] = (),
    catalog: ReadingCatalogStore | None = None,
    reading_store: ReadingStore | None = None,
    max_chars_per_material: int = 12_000,
    max_total_chars: int | None = None,
) -> list[dict[str, str]]:
    """Build bounded, source-labelled inputs for Mastery Path generation."""
    catalog = catalog or ReadingCatalogStore()
    reading_store = reading_store or ReadingStore(catalog.root)
    workspace = catalog.get_workspace(workspace_id)
    if workspace is None:
        raise ReadingError(f"reading workspace {workspace_id!r} not found")
    allowed = {tab.material.material_id for tab in workspace.tabs}
    selected = (
        list(dict.fromkeys(material_ids))
        if material_ids
        else [tab.material.material_id for tab in workspace.tabs]
    )
    if any(material_id not in allowed for material_id in selected):
        raise ReadingError("Mastery source does not belong to this reading workspace")

    tabs = {tab.material.material_id: tab for tab in workspace.tabs}
    records: list[dict[str, str]] = []
    if len(selected) > MAX_MASTERY_MATERIALS:
        raise ReadingError(f"Choose at most {MAX_MASTERY_MATERIALS} materials for one path.")
    budget = max_chars_per_material
    if max_total_chars is not None and selected:
        budget = max(1, min(budget, max_total_chars // len(selected)))
    for material_id in selected:
        records.append(
            {
                "id": material_id,
                "type": "reading",
                "title": tabs[material_id].material.title,
                "output": _planning_excerpt(reading_store, material_id, budget),
            }
        )
    return records


__all__ = [
    "MAX_MASTERY_MATERIALS",
    "OrganizedReadingNotes",
    "mastery_source_records",
    "organize_workspace_notes",
    "send_workspace_to_notebook",
]
