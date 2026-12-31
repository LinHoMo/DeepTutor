#!/usr/bin/env python3
"""Validate model-proposed section maps before they are used to build chapters.

The map is an explicit, auditable input: every paragraph must be covered exactly
once, sections must be contiguous, and titles/levels must be stated. It never
invents text; it only groups paragraphs that deterministic parsing already found.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

SOURCE_ID_RE = re.compile(r"^S\d{3}$")
ACCEPTED_VERSIONS = {"1.0"}
STRATEGIES = {"semantic", "hybrid"}


class StructureMapError(ValueError):
    """A section map that cannot be applied without losing or inventing text."""


def load_structure_map(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StructureMapError(f"无法读取 structure map：{exc}") from exc
    if not isinstance(data, dict):
        raise StructureMapError("structure map 根节点必须是对象")
    return data


def validate_structure_map(data: Dict[str, Any], paragraph_count: int, source_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if not isinstance(data, dict):
        raise StructureMapError("structure map 根节点必须是对象")
    for key in ("schema_version", "source_id", "strategy", "sections"):
        if key not in data:
            raise StructureMapError(f"structure map 缺少必填键：{key}")
    if data["schema_version"] not in ACCEPTED_VERSIONS:
        raise StructureMapError(f"structure map schema_version 必须是 {sorted(ACCEPTED_VERSIONS)}")
    if not isinstance(data["source_id"], str) or not SOURCE_ID_RE.match(data["source_id"]):
        raise StructureMapError("structure map.source_id 必须匹配 Sxxx")
    if source_id and data["source_id"] != source_id:
        raise StructureMapError(f"structure map.source_id={data['source_id']} 与 --source-id={source_id} 不一致")
    if data["strategy"] not in STRATEGIES:
        raise StructureMapError(f"structure map.strategy 必须是 {sorted(STRATEGIES)}")
    sections = data["sections"]
    if not isinstance(sections, list) or len(sections) < 2:
        raise StructureMapError("structure map.sections 至少需要 2 段；单段没有切章意义")
    if paragraph_count <= 0:
        raise StructureMapError("正文没有可切分的段落")
    expected_start = 1
    normalized: List[Dict[str, Any]] = []
    titles = set()
    for index, section in enumerate(sections, 1):
        if not isinstance(section, dict):
            raise StructureMapError(f"sections[{index}] 必须是对象")
        title = section.get("title")
        level = section.get("level")
        start = section.get("paragraph_start")
        end = section.get("paragraph_end")
        if not isinstance(title, str) or not title.strip():
            raise StructureMapError(f"sections[{index}].title 必须是非空字符串")
        if title.strip() in titles:
            raise StructureMapError(f"sections[{index}].title 重复：{title.strip()}")
        titles.add(title.strip())
        if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 6:
            raise StructureMapError(f"sections[{index}].level 必须是 1–6 的整数")
        if not isinstance(start, int) or isinstance(start, bool) or not isinstance(end, int) or isinstance(end, bool):
            raise StructureMapError(f"sections[{index}] 的 paragraph_start/end 必须是整数")
        if start != expected_start:
            raise StructureMapError(f"sections[{index}] 起点应为 {expected_start}，实际 {start}（不允许跳段或重叠）")
        if end < start:
            raise StructureMapError(f"sections[{index}] 的 paragraph_end 不能小于 paragraph_start")
        if end > paragraph_count:
            raise StructureMapError(f"sections[{index}] 的 paragraph_end={end} 超出正文段落数 {paragraph_count}")
        normalized.append(
            {"title": title.strip(), "level": level, "paragraph_start": start, "paragraph_end": end, "notes": section.get("notes", "")}
        )
        expected_start = end + 1
    if expected_start != paragraph_count + 1:
        raise StructureMapError(f"structure map 未覆盖最后一段：结束于 {expected_start - 1}，正文共 {paragraph_count} 段")
    return normalized
