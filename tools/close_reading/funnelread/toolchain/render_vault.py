#!/usr/bin/env python3
"""Project FunnelRead JSON assets into an Obsidian vault.

The vault is a human navigation layer, not a second content source:

- every book gets a book note, one note per theme, argument, concept and action;
- every note carries the asset version/hash in YAML frontmatter;
- multi-source assets only produce consensus/divergence relation notes, never
  copies of the selected single-book arguments;
- manifest.json binds the vault to the current assets, and optionally to the
  current release pointers in reanalysis/best.json.

Usage:
    python scripts/render_vault.py --results-dir project/investing
    python scripts/render_vault.py --results-dir project/investing --out project/investing/obsidian
"""

from __future__ import annotations

from lib.source_registry import single_asset_files  # noqa: E402

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_report import (  # noqa: E402
    argument_summary,
    argument_title,
    clean,
    first_sentence,
    sha256,
    truncate,
    yaml_scalar,
)
from lib.reading_view import (  # noqa: E402
    boundary_view,
    definition_of,
    detail,
    evidence_view,
    join_values,
    key_points,
    prose,
    short_label,
)

VAULT_SCHEMA = "vault-3"
GENERATOR = "render_vault.py"
GENERATOR_VERSION = "3"
PERSONAL_DIR = "个人层"
INVALID_STEM_RE = re.compile(r'[\\/:*?"<>|#^\[\]]')
CHAPTER_REF_RE = re.compile(r"^(S\d{3})#(C\d{3})-P(\d{4})$")
GRAPH_GROUPS = (
    ("book", "tag:#funnelread/book", "4F81BD"),
    ("theme", "tag:#funnelread/theme", "9BBB59"),
    ("argument", "tag:#funnelread/argument", "F79646"),
    ("concept", "tag:#funnelread/concept", "8064A2"),
    ("action", "tag:#funnelread/action", "4BACC6"),
    ("chapter", "tag:#funnelread/chapter", "BFBFBF"),
    ("consensus", "tag:#funnelread/consensus", "00B050"),
    ("divergence", "tag:#funnelread/divergence", "C00000"),
    ("concept_bridge", "tag:#funnelread/concept_bridge", "BA7517"),
    ("category", "tag:#funnelread/category", "FFFF00"),
)


# 文件名收尾：上游 truncate/short_label 可能留下省略号或半截标点，这里统一清掉。
_STEM_TAIL_NOISE = " .…·-—、，。；：！？!?"
_STEM_OPENERS = "（(《【「『“‘["
_STEM_BOUNDARIES = "，。；：、！？ ·」』”》）"


def safe_stem(value: Any, fallback: str = "未命名", limit: int = 72) -> str:
    """文件名短 stem：按语义边界截断，绝不留下尾部 `…` 或半截标点。"""
    raw = prose(value)
    truncated = len(raw) > limit or raw.endswith(("…", "..."))
    text = short_label(value, limit=limit)
    text = INVALID_STEM_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(_STEM_TAIL_NOISE)
    if truncated and text:
        # 被截断过的标题：退回最后一个标点/引号边界，而不是留半个词。
        boundary = max(text.rfind(mark) for mark in _STEM_BOUNDARIES)
        if boundary >= max(6, len(text) // 2):
            text = text[: boundary + 1].rstrip(_STEM_TAIL_NOISE)
    text = text.rstrip(_STEM_OPENERS).rstrip(_STEM_TAIL_NOISE)
    return text or fallback


def wikilink(stem: str) -> str:
    return f"[[{stem}]]"


def book_link(asset: Dict[str, Any], source_id: str) -> str:
    """书索引 wikilink；与 build_vault 预留的书笔记 stem 逐字一致。"""
    return wikilink(f"{source_id} {safe_stem(book_title(asset, source_id), limit=40)}")


def breadcrumb(book: str, middle: str = "") -> str:
    """叶子笔记正文顶部的一行面包屑：手机上随时能回到书索引。"""
    return f"{book} › {middle}" if middle else book


def linked_item(stem: str, description: Any = "", prefix: str = "- ") -> str:
    """`- [[链接]] — 说明`；说明与链接标题逐字相同时省略，避免手机上读两遍。"""
    text = clean(description)
    label = stem.split(" ", 1)[1].strip() if " " in stem else ""
    if not text or text == label:
        return f"{prefix}{wikilink(stem)}"
    return f"{prefix}{wikilink(stem)} — {text}"


def inline_list(values: Iterable[Any]) -> bool:
    values = [str(value) for value in values]
    return len(values) <= 4 and all(len(value) <= 48 and "\n" not in value for value in values)


def frontmatter(data: Dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in data.items():
        if isinstance(value, list):
            if inline_list(value):
                lines.append(f"{key}: [{', '.join(yaml_scalar(str(item)) for item in value)}]")
            else:
                lines.append(f"{key}:")
                for item in value:
                    lines.append(f"  - {yaml_scalar(str(item))}")
        elif isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, (int, float)):
            lines.append(f"{key}: {value}")
        elif value is None:
            lines.append(f"{key}: null")
        else:
            lines.append(f"{key}: {yaml_scalar(value)}")
    lines.extend(["---", ""])
    return "\n".join(lines)


def write_note(root: Path, path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8", newline="\n")
    return path


def relative(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def book_title(asset: Dict[str, Any], source_id: str) -> str:
    meta = asset.get("metadata") or {}
    title = clean(meta.get("title")) or source_id
    title = re.sub(r"[：:]\s*漏斗精读.*$", "", title).strip()
    title = re.sub(r"[（(]\s*漏斗精读\s*[）)]$", "", title).strip()
    return title or source_id


def split_paragraphs(text: Any) -> List[str]:
    return [clean(part) for part in re.split(r"\n\s*\n", str(text or "").strip()) if clean(part)]


def ref_block_id(ref: str) -> str:
    return str(ref).replace("#", "-")


def ref_chapter_id(ref: str) -> Optional[str]:
    match = CHAPTER_REF_RE.match(str(ref))
    return match.group(2) if match else None


def source_ref_link(ref: str, chapter_stems: Dict[str, str]) -> str:
    """Return a chapter-block link when the anchor resolves, else a code ref."""
    chapter_id = ref_chapter_id(ref)
    stem = chapter_stems.get(chapter_id or "")
    if not stem:
        return f"`{ref}`"
    return f"[[{stem}#^{ref_block_id(ref)}|{ref}]]"


def chapter_link(chapter_id: str, chapter_stems: Dict[str, str]) -> str:
    stem = chapter_stems.get(str(chapter_id))
    return wikilink(stem) if stem else f"`{chapter_id}`"


def multi_source_ref_link(ref: str, chapter_stems_by_source: Dict[str, Dict[str, str]]) -> str:
    """多书锚点：先按 source_id 取该书的章节表，避免两书同章节号互相串台。"""
    match = re.match(r"^(S\d{3})#", str(ref))
    stems = chapter_stems_by_source.get(match.group(1)) if match else None
    return source_ref_link(str(ref), stems or {})


def load_chapter_sources(results_dir: Path) -> List[Dict[str, Any]]:
    """Load extracted children.jsonl as source-note input, keyed by source_id."""
    sources: List[Dict[str, Any]] = []
    extracted = results_dir / "extracted"
    if not extracted.is_dir():
        return sources
    for manifest_path in sorted(extracted.glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        source_id = str(manifest.get("source_id") or "")
        children_path = manifest_path.parent / "children.jsonl"
        if not source_id or not children_path.is_file():
            continue
        rows: List[Dict[str, Any]] = []
        for line in children_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(row.get("source_id") or "") == source_id:
                rows.append(row)
        if not rows:
            continue

        chapter_map: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for row in sorted(rows, key=lambda item: (int(item.get("sequence") or 0), str(item.get("chapter_id") or ""))):
            chapter_id = str(row.get("chapter_id") or "")
            if not chapter_id:
                continue
            if chapter_id not in chapter_map:
                chapter_map[chapter_id] = {
                    "chapter_id": chapter_id,
                    "title": clean(row.get("chapter_title")) or chapter_id,
                    "section_path": row.get("section_path") or [],
                    "pages": [],
                    "paragraphs": [],
                    "source_refs": [],
                    "sequence": int(row.get("sequence") or 0),
                }
                order.append(chapter_id)
            chapter = chapter_map[chapter_id]
            for page in row.get("pages") or []:
                if str(page) not in [str(item) for item in chapter["pages"]]:
                    chapter["pages"].append(str(page))
            paragraphs = split_paragraphs(row.get("text"))
            refs = [str(ref) for ref in row.get("source_refs") or []]
            for index, paragraph in enumerate(paragraphs):
                ref = refs[index] if index < len(refs) else ""
                chapter["paragraphs"].append(
                    {
                        "text": paragraph,
                        "source_ref": ref,
                        "block_id": ref_block_id(ref) if ref else f"{source_id}-{chapter_id}-P{index + 1:04d}",
                    }
                )
            for ref in refs:
                if ref not in chapter["source_refs"]:
                    chapter["source_refs"].append(ref)
        chapters = [chapter_map[chapter_id] for chapter_id in order]
        sources.append(
            {
                "source_id": source_id,
                "path": children_path,
                "sha256": sha256(children_path),
                "chapters": chapters,
            }
        )
    return sources


def render_chapter(
    asset: Dict[str, Any],
    asset_path: Path,
    source_id: str,
    chapter: Dict[str, Any],
    stem: str,
    chapter_source_sha256: str,
    argument_stems: Dict[str, str],
    argument_titles: Dict[str, str],
    theme_stems: Dict[str, str],
    theme_titles: Dict[str, str],
    theme_by_argument: Dict[str, Dict[str, Any]],
) -> str:
    chapter_id = str(chapter.get("chapter_id"))
    title = clean(chapter.get("title")) or chapter_id
    paragraphs = chapter.get("paragraphs") or []
    refs = [str(ref) for ref in chapter.get("source_refs") or []]
    ref_set = set(refs)
    cited_arguments = [
        argument_id
        for argument_id, argument in (
            (str(item.get("argument_id")), item) for item in asset.get("core_arguments") or []
        )
        if ref_set & {str(ref) for ref in argument.get("source_refs") or []}
    ]
    theme_ids: List[str] = []
    for argument_id in cited_arguments:
        theme = theme_by_argument.get(argument_id)
        if theme:
            tid = theme_id(source_id, (asset.get("theme_tree") or []).index(theme))
            if tid not in theme_ids:
                theme_ids.append(tid)
    data = {
        "funnelread_type": "chapter",
        "chapter_id": chapter_id,
        "chapter_title": title,
        "book": book_link(asset, source_id),
        "section_path": [prose(item) for item in chapter.get("section_path") or []],
        "pages": chapter.get("pages") or [],
        # 全量锚点已在正文逐段列出（每段带 canonical ref 与块 ID），frontmatter 只留
        # 首尾锚点与计数：126 项数组曾让元数据行数超过正文，手机上全是 YAML。
        "source_ref_count": len(refs),
        "source_ref_first": refs[0] if refs else None,
        "source_ref_last": refs[-1] if refs else None,
        "argument_ids": cited_arguments,
        "theme_ids": theme_ids,
        "paragraph_count": len(paragraphs),
        "asset_version": str((asset.get("metadata") or {}).get("asset_version") or "unknown"),
        "asset_sha256": sha256(asset_path),
        "chapter_source_sha256": chapter_source_sha256,
        "tags": [
            "funnelread/chapter",
            f"book/{source_id}",
            f"chapter/{chapter_id}",
        ],
    }
    section_path = " > ".join(clean(item) for item in chapter.get("section_path") or []) or "未登记"
    pages = "、".join(str(page) for page in chapter.get("pages") or []) or "未登记"
    lead = detail(paragraphs[0].get("text"), 120) if paragraphs else "本章无可投影段落。"
    theme_middle = next(
        (wikilink(theme_stems[tid]) for tid in theme_ids if tid in theme_stems),
        "章节",
    )
    lines = [
        frontmatter(data),
        f"# {chapter_id} {title}",
        "",
        breadcrumb(book_link(asset, source_id), theme_middle),
        "",
        "> [!abstract] 本章导读",
        f"> {lead}",
        "",
        f"> [!info]- 章节信息（展开）",
        f"> 位置：{section_path} · 页码：{pages} · {len(refs)} 个锚点 · {len(paragraphs)} 个段落",
        "> 本页保留完整段落文字供手机核对；原文仍以 `extracted/` 与来源文件为准。",
        "",
        "## 被哪些论点引用",
    ]
    if cited_arguments:
        for argument_id in cited_arguments:
            if argument_id in argument_stems:
                lines.append(linked_item(argument_stems[argument_id], argument_titles.get(argument_id, "")))
    else:
        lines.append("- 本章未被核心论点直接引用；仍保留块 ID 供定位。")
    if theme_ids:
        lines.extend(["", "## 所属主题"])
        for tid in theme_ids:
            if tid in theme_stems:
                lines.append(linked_item(theme_stems[tid], theme_titles.get(tid, "")))
    lines.extend(
        [
            "",
            f"> [!quote]- 原文块锚点（{len(paragraphs)} 段 · 展开核对）",
            "> 段落文字来自提取层，整段保留不截断，便于在手机上核对原句；原文以 `extracted/` 与来源文件为准。",
            # CommonMark：不带 > 的空行会结束 blockquote，折叠就只盖住标题两行。
            ">",
        ]
    )
    if paragraphs:
        for index, paragraph in enumerate(paragraphs, start=1):
            ref = str(paragraph.get("source_ref") or "")
            block_id = str(paragraph.get("block_id") or "")
            label = ref or f"{chapter_id}-P{index:04d}"
            lines.append(f"> - `{label}` {prose(paragraph.get('text'))} ^{block_id}")
    else:
        lines.append("> - 该章没有可投影的正文段落。")
    return "\n".join(lines)


def render_dataview(results_name: str, counts: Dict[str, int], generated_at: str) -> str:
    data = {
        "funnelread_type": "dataview",
        "category": results_name,
        "generated_at": generated_at,
        "tags": ["funnelread/dataview", f"category/{results_name}"],
    }
    lines = [
        frontmatter(data),
        "# Dataview 索引",
        "",
        "> [!info] 可选视图",
        "> 需要 Obsidian Dataview 插件；这些查询只提供浏览视图，不修改笔记内容。",
        "> 手机端要在「设置 → 第三方插件」里手动安装并启用 Dataview，否则本页只显示代码块。",
        "> 每个查询都带 LIMIT，只列前若干条；完整清单看书索引与主题页。",
        "",
        "## 书籍",
        "",
        "```dataview",
        "TABLE argument_count, theme_count, chapter_count AS \"章\", asset_version",
        "FROM \"books\"",
        "WHERE funnelread_type = \"book\"",
        "SORT file.name ASC",
        "LIMIT 50",
        "```",
        "",
        "## 论点",
        "",
        "```dataview",
        "TABLE confidence, statement_type, evidence_count, book",
        "FROM \"books\"",
        "WHERE funnelread_type = \"argument\"",
        "SORT confidence ASC",
        "LIMIT 60",
        "```",
        "",
        "## 主题",
        "",
        "```dataview",
        "TABLE book, argument_ids",
        "FROM \"books\"",
        "WHERE funnelread_type = \"theme\"",
        "SORT file.name ASC",
        "LIMIT 50",
        "```",
        "",
        "## 章节",
        "",
        "```dataview",
        "TABLE chapter_title AS \"章节\", paragraph_count AS \"段落\"",
        "FROM \"books\"",
        "WHERE funnelread_type = \"chapter\"",
        "SORT file.name ASC",
        "LIMIT 40",
        "```",
        "",
        "## 行动",
        "",
        "```dataview",
        "TABLE step, book",
        "FROM \"books\"",
        "WHERE funnelread_type = \"action\"",
        "SORT step ASC",
        "LIMIT 50",
        "```",
        "",
        "## 多书关系",
        "",
        "```dataview",
        "TABLE relation_id, category, classification, source_ids",
        "FROM \"multi\"",
        "WHERE funnelread_type = \"consensus\" OR funnelread_type = \"divergence\"",
        "SORT file.name ASC",
        "LIMIT 50",
        "```",
        "",
        f"当前投影：{counts.get('arguments', 0)} 个论点、{counts.get('concepts', 0)} 个概念、"
        f"{counts.get('actions', 0)} 个行动、{counts.get('chapters', 0)} 个章节。",
    ]
    return "\n".join(lines)


def render_graph_guide(results_name: str, graph_groups: List[Tuple[str, str, str]], graph_path: str) -> str:
    data = {
        "funnelread_type": "graph_guide",
        "category": results_name,
        "graph_config": graph_path,
        "tags": ["funnelread/graph", f"category/{results_name}"],
    }
    lines = [
        frontmatter(data),
        "# Graph 视图",
        "",
        "> [!info] 图谱配置",
        f"> 已生成 `.obsidian/graph.json`。打开 Obsidian 的 Graph View，颜色分组会把不同类型的笔记分开；可直接在 Obsidian 里继续调整力学参数。",
        "",
        "## 颜色分组",
        "",
        "| 类型 | 查询 | 颜色 |",
        "|---|---|---|",
    ]
    for label, query, color in graph_groups:
        lines.append(f"| {label} | `{query}` | `#{color}` |")
    lines.extend(
        [
            "",
            "## 推荐布局",
            "",
            "- 先看 `books/` 下的书索引，再沿主题/论点/章节链接向下钻。",
            "- 关闭孤立节点，避免把未生成的占位笔记带进图。",
            "- 论点节点按置信度标签着色；章节节点用灰色作为“原文落点”，不要当成结论节点。",
            "- 多书层只连接书索引和共识/分歧关系，不复制单书论点。",
        ]
    )
    return "\n".join(lines)


def write_graph_config(out_dir: Path) -> Dict[str, Any]:
    path = out_dir / ".obsidian" / "graph.json"
    graph: Dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                graph = loaded
        except (OSError, json.JSONDecodeError):
            graph = {}
    for key, value in (
        ("collapse-filter", True),
        ("search", ""),
        ("showTags", False),
        ("showAttachments", False),
        ("hideUnresolved", False),
        ("showOrphans", True),
        ("collapse-color-groups", False),
        ("collapse-display", True),
        ("showArrow", False),
        ("textFadeMultiplier", 0),
        ("nodeSizeMultiplier", 1),
        ("lineSizeMultiplier", 1),
        ("collapse-forces", True),
        ("centerStrength", 0.518713248970312),
        ("repelStrength", 10),
        ("linkStrength", 1),
        ("linkDistance", 250),
    ):
        graph.setdefault(key, value)
    groups = graph.get("colorGroups")
    if not isinstance(groups, list):
        groups = []
    existing_queries = {str(group.get("query")) for group in groups if isinstance(group, dict)}
    for _, query, color in GRAPH_GROUPS:
        if query not in existing_queries:
            groups.append({"query": query, "color": {"a": 1, "rgb": int(color, 16)}})
            existing_queries.add(query)
    graph["colorGroups"] = groups
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"path": path, "groups": [{"type": label, "query": query, "color": color} for label, query, color in GRAPH_GROUPS]}


def theme_id(source_id: str, index: int) -> str:
    return f"{source_id}-T{index + 1:02d}"


def concept_id(source_id: str, index: int) -> str:
    return f"{source_id}-K{index + 1:02d}"


def action_id(source_id: str, index: int) -> str:
    return f"{source_id}-ACT{index + 1:02d}"


def action_title(action: Dict[str, Any]) -> str:
    text = clean(action.get("action"))
    for mark in ("，", "；", "。"):
        if mark in text:
            text = text.split(mark, 1)[0]
            break
    return truncate(text, 22)


def best_info(results_dir: Path) -> Tuple[Optional[Path], Dict[str, Any]]:
    path = results_dir / "reanalysis" / "best.json"
    if not path.is_file():
        return None, {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return path, {}
    return path, data


def best_book(data: Dict[str, Any], source_id: str) -> Dict[str, Any]:
    return ((data.get("books") or {}).get(source_id) or {})


def related_by_refs(
    items: List[Dict[str, Any]], refs: Iterable[str], limit: int = 5
) -> List[Tuple[int, Dict[str, Any]]]:
    refs_set = {str(ref) for ref in refs}
    scored: List[Tuple[int, Dict[str, Any]]] = []
    for item in items:
        overlap = refs_set & {str(ref) for ref in item.get("source_refs") or []}
        if overlap:
            scored.append((len(overlap), item))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("argument_id") or pair[1].get("term") or "")))
    return scored[:limit]


def render_argument(
    asset: Dict[str, Any],
    asset_path: Path,
    source_id: str,
    argument: Dict[str, Any],
    theme: Optional[Dict[str, Any]],
    theme_stem: Optional[str],
    concept_stems: Dict[str, str],
    action_stems: Dict[str, str],
    chapter_stems: Dict[str, str],
    argument_stems: Optional[Dict[str, str]] = None,
    argument_titles: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    argument_id = str(argument.get("argument_id") or "UNKNOWN")
    title = argument_title(argument)
    stem = f"{argument_id} {safe_stem(title, limit=44)}"
    display = argument.get("display") if isinstance(argument.get("display"), dict) else {}
    evidence = argument.get("evidence") or []
    counter = argument.get("counter_evidence") or []
    concepts = related_by_refs(asset.get("key_concepts") or [], argument.get("source_refs") or [])
    actions = related_by_refs(asset.get("action_guide") or [], argument.get("source_refs") or [])
    tags = [
        "funnelread/argument",
        f"book/{source_id}",
        f"statement/{clean(argument.get('statement_type'))}",
        f"confidence/{clean(argument.get('confidence'))}",
    ]
    if theme:
        tags.append(f"theme/{theme_id(source_id, (asset.get('theme_tree') or []).index(theme))}")
    data = {
        "funnelread_type": "argument",
        "argument_id": argument_id,
        "book": book_link(asset, source_id),
        "theme": wikilink(theme_stem) if theme_stem else None,
        "statement_type": clean(argument.get("statement_type")),
        "confidence": clean(argument.get("confidence")),
        "evidence_count": len(evidence),
        "source_ref_count": len(argument.get("source_refs") or []),
        "asset_version": str((asset.get("metadata") or {}).get("asset_version") or "unknown"),
        "asset_sha256": sha256(asset_path),
        "source_refs": argument.get("source_refs") or [],
        "aliases": display.get("aliases") or [],
        "tags": tags,
    }
    lines = [
        frontmatter(data),
        f"# {argument_id} {title}",
        "",
        breadcrumb(book_link(asset, source_id), wikilink(theme_stem) if theme_stem else "论点"),
        "",
        "> [!summary] 一句话",
        f"> {argument_summary(argument)}",
        "",
        "## 要点",
    ]
    points = key_points(argument)
    lines.extend(f"- {point}" for point in points) if points else lines.append("- 见下方完整主张与证据。")
    lines.extend(["", "## 边界", f"- {boundary_view(argument)}"])
    lines.extend(["", f"> [!note]- 完整主张（展开读）", f"> {detail(argument.get('argument'), 500)}"])
    lines.extend(["", f"> [!quote]- 证据与出处（{len(evidence_view(argument))} 条 · 展开核对）"])
    for item in evidence_view(argument):
        refs = "、".join(source_ref_link(str(ref), chapter_stems) for ref in item["source_refs"]) or "锚点见论点级引用"
        lines.append(f"> - {item['claim']} — {refs}")
    if not evidence_view(argument):
        lines.append("> - 本论点未登记逐条证据；不得把摘要当原文。")
    lines.extend(["", "## 关联"])
    if theme_stem:
        lines.append(f"- 主题：{wikilink(theme_stem)}")
    if concepts:
        lines.append("- 概念：" + "、".join(wikilink(concept_stems.get(concept_id(source_id, (asset.get('key_concepts') or []).index(item)))) for _, item in concepts))
    if actions:
        lines.append("- 行动：" + "、".join(wikilink(action_stems.get(action_id(source_id, (asset.get('action_guide') or []).index(item)))) for _, item in actions))
    if not theme_stem and not concepts and not actions:
        lines.append("- 暂无单向关联。")
    lines.extend(["", "## 来源锚点"])
    refs = argument.get("source_refs") or []
    lines.extend(f"- {source_ref_link(str(ref), chapter_stems)}" for ref in refs) if refs else lines.append("- 无")
    lines.extend(theme_navigation(argument_id, theme, argument_stems or {}, argument_titles or {}))
    return stem, "\n".join(lines)


def theme_navigation(
    argument_id: str,
    theme: Optional[Dict[str, Any]],
    argument_stems: Dict[str, str],
    argument_titles: Dict[str, str],
) -> List[str]:
    """同主题前后篇：手机上读完一条论点可以直接跳到下一条，不用回主题页。"""
    siblings = [str(item) for item in (theme or {}).get("argument_ids") or []]
    if argument_id not in siblings:
        return []
    position = siblings.index(argument_id)
    navigation: List[str] = []
    for label, neighbour in (("上一篇", position - 1), ("下一篇", position + 1)):
        if 0 <= neighbour < len(siblings):
            neighbour_id = siblings[neighbour]
            if neighbour_id in argument_stems:
                navigation.append(
                    linked_item(argument_stems[neighbour_id], argument_titles.get(neighbour_id, ""), prefix=f"- {label}：")
                )
    if not navigation:
        return []
    return ["", "## 同主题前后篇", *navigation]


def render_theme(
    asset: Dict[str, Any],
    asset_path: Path,
    source_id: str,
    theme: Dict[str, Any],
    index: int,
    stem: str,
    argument_stems: Dict[str, str],
    argument_titles: Dict[str, str],
    chapter_stems: Dict[str, str],
    chapter_titles: Dict[str, str],
) -> str:
    tid = theme_id(source_id, index)
    data = {
        "funnelread_type": "theme",
        "theme_id": tid,
        "book": book_link(asset, source_id),
        "argument_ids": theme.get("argument_ids") or [],
        "asset_version": str((asset.get("metadata") or {}).get("asset_version") or "unknown"),
        "asset_sha256": sha256(asset_path),
        "tags": ["funnelread/theme", f"book/{source_id}", f"theme/{tid}"],
    }
    lines = [
        frontmatter(data),
        f"# {tid} {clean(theme.get('theme'))}",
        "",
        breadcrumb(book_link(asset, source_id), "主题"),
        "",
        "> [!abstract] 主题",
        f"> {clean(theme.get('summary'))}",
        "",
        "## 论点",
    ]
    for argument_id in theme.get("argument_ids") or []:
        stem_for_argument = argument_stems.get(str(argument_id))
        if stem_for_argument:
            lines.append(linked_item(stem_for_argument, argument_titles.get(str(argument_id), "")))
    lines.extend(["", "## 覆盖章节"])
    chapters = theme.get("chapter_ids") or []
    if chapters:
        for chapter_id in chapters:
            stem_for_chapter = chapter_stems.get(str(chapter_id))
            if stem_for_chapter:
                lines.append(linked_item(stem_for_chapter, chapter_titles.get(str(chapter_id), "")))
            else:
                lines.append(f"- `{chapter_id}`")
    else:
        lines.append("未登记")
    # 机器可读的主题覆盖数据移到隐藏注释：checker/dataview 都不读 frontmatter 里的
    # chapter_ids/source_refs，留在 YAML 只会让主题笔记的元数据行数超过正文。
    hidden = {
        "chapter_ids": theme.get("chapter_ids") or [],
        "source_refs": theme.get("source_refs") or [],
    }
    if any(hidden.values()):
        lines.extend(["", f"<!-- funnelread:theme-meta {json.dumps(hidden, ensure_ascii=False)} -->"])
    return "\n".join(lines)


def render_concept(
    asset: Dict[str, Any],
    asset_path: Path,
    source_id: str,
    concept: Dict[str, Any],
    index: int,
    stem: str,
    argument_stems: Dict[str, str],
    argument_titles: Dict[str, str],
    chapter_stems: Optional[Dict[str, str]] = None,
) -> str:
    cid = concept_id(source_id, index)
    related = related_by_refs(asset.get("core_arguments") or [], concept.get("source_refs") or [])
    data = {
        "funnelread_type": "concept",
        "concept_id": cid,
        "term": clean(concept.get("term")),
        "book": book_link(asset, source_id),
        "source_refs": concept.get("source_refs") or [],
        "asset_version": str((asset.get("metadata") or {}).get("asset_version") or "unknown"),
        "asset_sha256": sha256(asset_path),
        "tags": ["funnelread/concept", f"book/{source_id}", f"concept/{cid}"],
    }
    lines = [
        frontmatter(data),
        f"# {cid} {clean(concept.get('term'))}",
        "",
        breadcrumb(book_link(asset, source_id), "概念"),
        "",
        "> [!info] 定义",
        f"> {definition_of(concept)}",
        "",
        "## 出现的论点",
    ]
    for _, argument in related:
        argument_id = str(argument.get("argument_id"))
        if argument_id in argument_stems:
            lines.append(linked_item(argument_stems[argument_id], argument_titles.get(argument_id, "")))
    if not related:
        lines.append("- 暂无直接关联的论点。")
    lines.extend(["", "## 来源锚点"])
    refs = concept.get("source_refs") or []
    lines.extend(f"- {source_ref_link(str(ref), chapter_stems or {})}" for ref in refs) if refs else lines.append("- 无")
    return "\n".join(lines)


def render_action(
    asset: Dict[str, Any],
    asset_path: Path,
    source_id: str,
    action: Dict[str, Any],
    index: int,
    stem: str,
    argument_stems: Dict[str, str],
    argument_titles: Dict[str, str],
    chapter_stems: Optional[Dict[str, str]] = None,
) -> str:
    aid = action_id(source_id, index)
    related = related_by_refs(asset.get("core_arguments") or [], action.get("source_refs") or [])
    data = {
        "funnelread_type": "action",
        "action_id": aid,
        "step": action.get("step"),
        "book": book_link(asset, source_id),
        "prerequisites": action.get("prerequisites") or [],
        "source_refs": action.get("source_refs") or [],
        "asset_version": str((asset.get("metadata") or {}).get("asset_version") or "unknown"),
        "asset_sha256": sha256(asset_path),
        "tags": ["funnelread/action", f"book/{source_id}", f"action/{aid}"],
    }
    lines = [
        frontmatter(data),
        f"# {aid} {clean(action_title(action))}",
        "",
        breadcrumb(book_link(asset, source_id), "行动"),
        "",
        "> [!todo] 行动",
        f"> {clean(action.get('action'))}",
        "",
        "## 依据",
        clean(action.get("basis")),
    ]
    lines.extend(["", "## 前置条件"])
    prerequisites = action.get("prerequisites") or []
    lines.extend(f"- {clean(item)}" for item in prerequisites) if prerequisites else lines.append("- 未登记")
    notes = action.get("notes") or []
    note_items = notes if isinstance(notes, (list, tuple)) else [notes]
    if join_values(note_items):
        lines.extend(["", "## 备注"])
        lines.extend(f"- {prose(item)}" for item in note_items if prose(item))
    lines.extend(["", "## 关联论点"])
    for _, argument in related:
        argument_id = str(argument.get("argument_id"))
        if argument_id in argument_stems:
            lines.append(linked_item(argument_stems[argument_id], argument_titles.get(argument_id, "")))
    if not related:
        lines.append("- 暂无直接关联的论点。")
    lines.extend(["", "## 来源锚点"])
    refs = action.get("source_refs") or []
    lines.extend(f"- {source_ref_link(str(ref), chapter_stems or {})}" for ref in refs) if refs else lines.append("- 无")
    return "\n".join(lines)


def render_book(
    asset: Dict[str, Any],
    asset_path: Path,
    source_id: str,
    stem: str,
    theme_stems: Dict[str, str],
    argument_stems: Dict[str, str],
    concept_stems: Dict[str, str],
    action_stems: Dict[str, str],
    chapters: List[Dict[str, Any]],
    chapter_stems: Dict[str, str],
    chapter_titles: Dict[str, str],
    release: Optional[Dict[str, Any]],
) -> str:
    meta = asset.get("metadata") or {}
    topic = asset.get("core_topic") or {}
    contract = meta.get("reading_contract") or {}
    themes = asset.get("theme_tree") or []
    arguments = asset.get("core_arguments") or []
    concepts = asset.get("key_concepts") or []
    actions = asset.get("action_guide") or []
    theme_by_argument: Dict[str, Dict[str, Any]] = {}
    for theme in themes:
        for argument_id in theme.get("argument_ids") or []:
            theme_by_argument[str(argument_id)] = theme
    data = {
        "funnelread_type": "book",
        "source_id": source_id,
        "title": book_title(asset, source_id),
        "asset_version": str(meta.get("asset_version") or "unknown"),
        "asset_sha256": sha256(asset_path),
        "schema_version": asset.get("schema_version"),
        "scope": contract.get("scope"),
        "reader_status": meta.get("reader_status", "not_tested"),
        "argument_count": len(arguments),
        "theme_count": len(themes),
        "chapter_count": len(chapters),
        "concept_count": len(concepts),
        "action_count": len(actions),
        "release": release.get("release") if release else None,
        "release_sha256": release.get("release_sha256") if release else None,
        "tags": ["funnelread/book", f"book/{source_id}", f"category/{asset_path.parent.parent.name or 'general'}"],
    }
    lines = [frontmatter(data), f"# {safe_stem(book_title(asset, source_id), limit=60)}", "", "> [!abstract] 一句话", f"> {first_sentence(topic.get('conclusion'), 120)}", "", "## 30 秒版"]
    question = clean(topic.get("question"))
    conclusion = first_sentence(topic.get("conclusion"), 110)
    if question:
        lines.append(f"- **本书回答**：{question}")
    if conclusion:
        lines.append(f"- **核心结论**：{conclusion}")
    framework = asset.get("logic_framework") or []
    if framework:
        lines.append("- **逻辑框架**：" + " → ".join(f"{item.get('step')}. {clean(item.get('title'))}" for item in framework[:4]))
    lines.extend(["", "## 主题"])
    for index, theme in enumerate(themes):
        tid = theme_id(source_id, index)
        lines.append(f"- {wikilink(theme_stems[tid])} — {clean(theme.get('summary'))}")
    if chapters:
        lines.extend(["", "## 章节目录", f"> [!example]- {len(chapters)} 章（原文落点）"])
        for chapter in chapters:
            chapter_id = str(chapter.get("chapter_id"))
            stem_for_chapter = chapter_stems.get(chapter_id)
            if stem_for_chapter:
                lines.append(linked_item(stem_for_chapter, clean(chapter.get("title")), prefix="> - "))
    # 手机竖屏最多 3 列常显：论点速查改成列表，不再用 4 列表格。
    lines.extend(["", "## 论点速查"])
    for argument in arguments:
        argument_id = str(argument.get("argument_id"))
        theme = theme_by_argument.get(argument_id)
        theme_name = clean(theme.get("theme")) if theme else "未归类"
        lines.append(
            f"- {wikilink(argument_stems[argument_id])}（{theme_name} · {clean(argument.get('confidence'))}）"
        )
    lines.extend(["", "## 关键概念"])
    for index, concept in enumerate(concepts):
        lines.append(linked_item(concept_stems[concept_id(source_id, index)], truncate(concept.get("definition"), 90)))
    lines.extend(["", "## 落地行动"])
    for index, action in enumerate(actions):
        lines.append(linked_item(action_stems[action_id(source_id, index)], clean(action.get("action"))))
    return "\n".join(lines)


def render_multi_consensus(
    multi: Dict[str, Any],
    multi_path: Path,
    item: Dict[str, Any],
    index: int,
    stem: str,
    book_stems: Dict[str, str],
    chapter_stems_by_source: Optional[Dict[str, Dict[str, str]]] = None,
) -> str:
    rid = f"M{index + 1:02d}"
    data = {
        "funnelread_type": "consensus",
        "relation_id": rid,
        "category": clean(item.get("category")),
        "source_ids": item.get("source_ids") or [],
        "confidence": clean(item.get("confidence")),
        "independence": clean(item.get("independence")),
        "asset_sha256": sha256(multi_path),
        "tags": ["funnelread/consensus", "multi/两书整合", f"relation/{rid}"],
    }
    lines = [frontmatter(data), f"# {rid} {clean(item.get('category')) or '共识'}", "", "> [!success] 共识", f"> {clean(item.get('consensus'))}", "", "## 互补点"]
    points = item.get("complementary_points") or []
    lines.extend(f"- {clean(point)}" for point in points) if points else lines.append("- 未登记")
    lines.extend(["", "## 涉及书籍"])
    for source_id in item.get("source_ids") or []:
        if source_id in book_stems:
            lines.append(f"- {wikilink(book_stems[source_id])}")
    lines.extend(["", "## 来源锚点"])
    refs = item.get("source_refs") or []
    lines.extend(
        f"- {multi_source_ref_link(str(ref), chapter_stems_by_source or {})}" for ref in refs
    ) if refs else lines.append("- 无")
    return "\n".join(lines)


def render_multi_divergence(
    multi: Dict[str, Any],
    multi_path: Path,
    item: Dict[str, Any],
    index: int,
    stem: str,
    book_stems: Dict[str, str],
    chapter_stems_by_source: Optional[Dict[str, Dict[str, str]]] = None,
) -> str:
    rid = f"D{index + 1:02d}"
    source_ids = sorted({str(source_id) for position in item.get("positions") or [] for source_id in position.get("source_ids") or []})
    data = {
        "funnelread_type": "divergence",
        "relation_id": rid,
        "classification": clean(item.get("classification")),
        "source_ids": source_ids,
        "asset_sha256": sha256(multi_path),
        "tags": ["funnelread/divergence", "multi/两书整合", f"relation/{rid}"],
    }
    lines = [frontmatter(data), f"# {rid} {clean(item.get('topic')) or '分歧'}", "", f"> [!warning] {clean(item.get('classification')) or '分歧'}", f"> {clean(item.get('topic'))}", "", "## 立场"]
    for position in item.get("positions") or []:
        source_list = [str(source_id) for source_id in position.get("source_ids") or []]
        links = "、".join(wikilink(book_stems[source_id]) for source_id in source_list if source_id in book_stems)
        lines.extend([f"### {links or '未标注来源'}", clean(position.get("position")), ""])
        for argument in position.get("arguments") or []:
            lines.append(f"- {clean(argument)}")
        refs = position.get("source_refs") or []
        if refs:
            lines.append("")
            lines.append("来源：" + "、".join(multi_source_ref_link(str(ref), chapter_stems_by_source or {}) for ref in refs))
        lines.append("")
    lines.extend(["## 共同点"])
    agreements = item.get("agreement") or []
    lines.extend(f"- {clean(agreement)}" for agreement in agreements) if agreements else lines.append("- 未登记")
    lines.extend(["", "## 语境差异"])
    differences = item.get("context_differences") or []
    lines.extend(f"- {clean(difference)}" for difference in differences) if differences else lines.append("- 未登记")
    lines.extend(["", "## 证据评估", clean(item.get("evidence_assessment"))])
    return "\n".join(lines)


def render_concept_bridge(
    multi: Dict[str, Any],
    multi_path: Path,
    stem: str,
    books: List[Dict[str, Any]],
) -> str:
    """跨书概念对照：并列展示两书概念，不虚构概念等价关系。"""
    data = {
        "funnelread_type": "concept_bridge",
        "asset_sha256": sha256(multi_path),
        "source_ids": [book["source_id"] for book in books],
        "tags": ["funnelread/concept_bridge", "multi/两书整合"],
    }
    lines = [
        frontmatter(data),
        f"# {stem}",
        "",
        "> [!info] 概念对照，不是概念合并",
        "> 两书没有同名概念；这里按书并列，便于你自己在「跨书 MOC」里建立关系。生成器不替你断言等价。",
        "",
    ]
    for book in books:
        source_id = book["source_id"]
        lines.extend([f"## {wikilink(book['book_stem'])}", ""])
        concepts = book["asset"].get("key_concepts") or []
        for index, concept in enumerate(concepts):
            cid = concept_id(source_id, index)
            concept_stem = book["concept_stems"].get(cid)
            if concept_stem:
                lines.append(f"- {wikilink(concept_stem)} — {definition_of(concept)}")
        if not concepts:
            lines.append("- 未登记概念。")
        lines.append("")
    return "\n".join(lines)


def render_multi_index(
    multi: Dict[str, Any],
    multi_path: Path,
    stem: str,
    consensus_stems: Dict[str, str],
    divergence_stems: Dict[str, str],
    book_stems: Dict[str, str],
    bridge_stems: Optional[Dict[str, str]] = None,
) -> str:
    meta = multi.get("metadata") or {}
    data = {
        "funnelread_type": "multi_index",
        "title": clean(meta.get("title")) or "多书整合",
        "asset_version": str(meta.get("asset_version") or "unknown"),
        "asset_sha256": sha256(multi_path),
        "tags": ["funnelread/multi", "multi/两书整合"],
    }
    lines = [frontmatter(data), f"# {clean(meta.get('title')) or '多书整合'}", "", "> [!abstract] 多书关系层", "> 只保留共识、互补与分歧，不复制单书论点。", "", "## 涉及书籍"]
    for source_id, book_stem in book_stems.items():
        lines.append(f"- {wikilink(book_stem)}")
    if bridge_stems:
        lines.extend(["", "## 概念对照"])
        for bridge_stem_value in bridge_stems.values():
            lines.append(f"- {wikilink(bridge_stem_value)}")
    lines.extend(["", "## 共识"])
    for rid, relation_stem in consensus_stems.items():
        lines.append(f"- {wikilink(relation_stem)}")
    lines.extend(["", "## 分歧"])
    for rid, relation_stem in divergence_stems.items():
        lines.append(f"- {wikilink(relation_stem)}")
    return "\n".join(lines)


PERSONAL_SHELF = """---
funnelread_layer: "personal"
personal_id: "shelf"
category: "{category}"
tags: ["funnelread/personal", "category/{category}"]
---

# 我的书架

> [!info] 你的笔记，不会被生成器覆盖
> 这里由你维护：状态、进度、评分、下一次读哪一章。重新生成 vault 不会改动本页。

{rows}

状态建议：`未读` / `在读` / `读完` / `搁置`。进度写章节号或百分比。
每本书一个条目，手机上直接改对应那一行，不用编辑表格。
"""

PERSONAL_NOTES = """---
funnelread_layer: "personal"
personal_id: "notes"
category: "{category}"
tags: ["funnelread/personal", "category/{category}"]
---

# 我的批注

> [!info] 你的笔记，不会被生成器覆盖
> 只写你自己的话。引用生成笔记时用 `[[论点ID 短标题]]`，不要在生成笔记里直接编辑。

## 待验证
-\x20

## 我不同意
-\x20

## 我的案例
-\x20

## 反向链接
-\x20
"""

PERSONAL_MOC = """---
funnelread_layer: "personal"
personal_id: "moc"
category: "{category}"
tags: ["funnelread/personal", "category/{category}"]
---

# 跨书 MOC

> [!info] 你的笔记，不会被生成器覆盖
> 用自己的问题做入口，把不同书的论点串起来。

## 我的问题

- 我的问题：
  - 相关论点：
  - 我的结论：

手机上照着上面的条目往下加：一个问题一个条目，论点用 `[[论点ID 短标题]]` 链过去。

## 常用入口
{entries}
"""


def prune_superseded_notes(out_dir: Path, manifest: Dict[str, Any]) -> List[str]:
    """删除上一版 manifest 登记、但本版不再生成的笔记。

    只处理旧的生成笔记名单，不碰用户笔记与个人层；避免标题改名后
    新旧笔记并存（真实出现过 M01/M02 与 D01–D04 各两份）。
    """
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    new_paths = {str(note.get("path")) for note in manifest.get("notes") or [] if note.get("path")}
    # 旧 manifest 可能已经被前几次重生成覆盖，所以再按 frontmatter 标记扫一遍：
    # 生成笔记带 funnelread_type，个人层带 funnelread_layer，用户自有笔记两者皆无。
    old_paths = {str(note.get("path")) for note in previous.get("notes") or [] if note.get("path")}
    candidates = set(old_paths)
    for path in out_dir.rglob("*.md"):
        relative_name = relative(path, out_dir)
        if relative_name.startswith(PERSONAL_DIR + "/"):
            continue
        try:
            head = path.read_text(encoding="utf-8")[:1200]
        except OSError:
            continue
        if re.search(r'^funnelread_type:\s*"', head, re.M):
            candidates.add(relative_name)
    personal_prefix = str(manifest.get("personal_layer", {}).get("path", PERSONAL_DIR)) + "/"
    removed: List[str] = []
    for name in sorted(candidates - new_paths):
        if name.startswith(personal_prefix):
            continue
        path = out_dir / name
        if path.is_file():
            path.unlink()
            removed.append(name)
    return removed


def build_personal_layer(out_dir: Path, results_name: str, books: List[Dict[str, Any]],
                         multi_relations: List[Dict[str, Any]]) -> List[Path]:
    """写入个人知识层模板；已存在的文件一律不覆盖。"""
    root = out_dir / PERSONAL_DIR
    root.mkdir(parents=True, exist_ok=True)
    # 列表式模板：手机上编辑表格极难，一本书一个条目、每个字段一行。
    shelf_entry = "- {book}\n  - 状态：未读\n  - 进度：\n  - 评分：\n  - 下一步："
    rows = "\n".join(
        shelf_entry.format(book=wikilink(book["book_stem"])) for book in books
    ) or shelf_entry.format(book="（把书名写成 [[书索引]] 链接）")
    entry_lines = [f"- {wikilink(book['book_stem'])}" for book in books]
    entry_lines += [f"- {wikilink(relation['stem'])}" for relation in multi_relations]
    entries = "\n".join(entry_lines) or "- "
    templates = {
        "00 我的书架.md": PERSONAL_SHELF.format(category=results_name, rows=rows),
        "01 我的批注.md": PERSONAL_NOTES.format(category=results_name),
        "02 跨书 MOC.md": PERSONAL_MOC.format(category=results_name, entries=entries),
    }
    created: List[Path] = []
    for name, text in templates.items():
        path = root / name
        if not path.exists():
            write_note(out_dir, path, text)
            created.append(path)
    return created


def build_vault(results_dir: Path, out_dir: Path, generated_at: Optional[str] = None) -> Dict[str, Any]:
    results_dir = results_dir.resolve()
    out_dir = out_dir.resolve()
    single_paths = single_asset_files(results_dir)  # 唯一实现：lib.source_registry
    if not single_paths:
        raise ValueError(f"no asset JSON (single/, multi/ or asset/) under {results_dir}")

    generated_at = generated_at or datetime.now(timezone.utc).isoformat()
    repo_root = results_dir.parent.parent
    best_path, best_data = best_info(results_dir)
    chapter_sources = load_chapter_sources(results_dir)
    chapter_source_by_source = {item["source_id"]: item for item in chapter_sources}
    used_stems: Set[str] = set()

    def unique_stem(base: str) -> str:
        candidate = base
        counter = 2
        while candidate.casefold() in used_stems:
            candidate = f"{base} {counter}"
            counter += 1
        used_stems.add(candidate.casefold())
        return candidate

    # First pass: read all assets and reserve stable stems before writing links.
    books: List[Dict[str, Any]] = []
    for asset_path in single_paths:
        asset = json.loads(asset_path.read_text(encoding="utf-8"))
        source_id = str(((asset.get("metadata") or {}).get("source_ids") or ["S000"])[0])
        title = book_title(asset, source_id)
        book_stem = unique_stem(f"{source_id} {safe_stem(title, limit=40)}")
        chapter_source = chapter_source_by_source.get(source_id)
        chapters = chapter_source["chapters"] if chapter_source else []
        chapter_stems: Dict[str, str] = {}
        chapter_titles: Dict[str, str] = {}
        for chapter in chapters:
            chapter_id = str(chapter.get("chapter_id"))
            chapter_titles[chapter_id] = clean(chapter.get("title")) or chapter_id
            chapter_stems[chapter_id] = unique_stem(
                f"{source_id}-{chapter_id} {safe_stem(chapter_titles[chapter_id], limit=42)}"
            )
        theme_stems: Dict[str, str] = {}
        for index, theme in enumerate(asset.get("theme_tree") or []):
            tid = theme_id(source_id, index)
            theme_stems[tid] = unique_stem(f"{tid} {safe_stem(theme.get('theme'), limit=42)}")
        argument_stems: Dict[str, str] = {}
        argument_titles: Dict[str, str] = {}
        for argument in asset.get("core_arguments") or []:
            argument_id = str(argument.get("argument_id"))
            title = argument_title(argument)
            argument_titles[argument_id] = title
            argument_stems[argument_id] = unique_stem(f"{argument_id} {safe_stem(title, limit=44)}")
        concept_stems: Dict[str, str] = {}
        for index, concept in enumerate(asset.get("key_concepts") or []):
            cid = concept_id(source_id, index)
            concept_stems[cid] = unique_stem(f"{cid} {safe_stem(concept.get('term'), limit=42)}")
        action_stems: Dict[str, str] = {}
        for index, action in enumerate(asset.get("action_guide") or []):
            aid = action_id(source_id, index)
            action_stems[aid] = unique_stem(f"{aid} {safe_stem(action_title(action), limit=42)}")
        books.append(
            {
                "asset": asset,
                "path": asset_path,
                "source_id": source_id,
                "book_stem": book_stem,
                "theme_stems": theme_stems,
                "argument_stems": argument_stems,
                "argument_titles": argument_titles,
                "concept_stems": concept_stems,
                "action_stems": action_stems,
                "chapters": chapters,
                "chapter_source": chapter_source,
                "chapter_stems": chapter_stems,
                "chapter_titles": chapter_titles,
            }
        )

    book_stems = {book["source_id"]: book["book_stem"] for book in books}
    chapter_stems_by_source = {book["source_id"]: book["chapter_stems"] for book in books}
    multi_paths = sorted((results_dir / "multi").glob("*.json"))
    multi_relations: List[Dict[str, Any]] = []
    for multi_path in multi_paths:
        multi = json.loads(multi_path.read_text(encoding="utf-8"))
        multi_stem = unique_stem(f"M00 {safe_stem((multi.get('metadata') or {}).get('title'), limit=40)}")
        consensus_stems: Dict[str, str] = {}
        divergence_stems: Dict[str, str] = {}
        for index, item in enumerate(multi.get("consensus_lib") or []):
            rid = f"M{index + 1:02d}"
            # 同类共识可能同名（真实数据 M01/M02 都是"自我与资金纪律"），
            # 用共识正文的前半句做区分标签，避免 "M02 ... 2" 这种无信息文件名。
            label = short_label(item.get("consensus") or item.get("category"), limit=26)
            consensus_stems[rid] = unique_stem(f"{rid} {label}")
        for index, item in enumerate(multi.get("divergence_list") or []):
            rid = f"D{index + 1:02d}"
            divergence_stems[rid] = unique_stem(f"{rid} {safe_stem(item.get('topic'), limit=42)}")
        multi_relations.append(
            {
                "asset": multi,
                "path": multi_path,
                "stem": multi_stem,
                "consensus_stems": consensus_stems,
                "divergence_stems": divergence_stems,
            }
        )

    manifest_notes: List[Dict[str, Any]] = []

    def record(path: Path, note_type: str, note_id: str, title: str, source_ids: List[str]) -> None:
        manifest_notes.append(
            {
                "path": relative(path, out_dir),
                "type": note_type,
                "id": note_id,
                "title": title,
                "source_ids": source_ids,
            }
        )

    book_records: List[Dict[str, Any]] = []
    chapter_source_records: List[Dict[str, Any]] = []
    for book in books:
        asset = book["asset"]
        path = book["path"]
        source_id = book["source_id"]
        best_book_record = best_book(best_data, source_id)
        book_note = out_dir / "books" / book["book_stem"] / f"{book['book_stem']}.md"
        theme_root = out_dir / "books" / book["book_stem"] / "themes"
        argument_root = out_dir / "books" / book["book_stem"] / "arguments"
        concept_root = out_dir / "books" / book["book_stem"] / "concepts"
        action_root = out_dir / "books" / book["book_stem"] / "actions"
        chapter_root = out_dir / "books" / book["book_stem"] / "chapters"
        theme_by_argument: Dict[str, Dict[str, Any]] = {}
        for theme in asset.get("theme_tree") or []:
            for argument_id in theme.get("argument_ids") or []:
                theme_by_argument[str(argument_id)] = theme
        write_note(out_dir, book_note, render_book(asset, path, source_id, book["book_stem"], book["theme_stems"], book["argument_stems"], book["concept_stems"], book["action_stems"], book["chapters"], book["chapter_stems"], book["chapter_titles"], best_book_record))
        record(book_note, "book", source_id, book_title(asset, source_id), [source_id])
        for index, theme in enumerate(asset.get("theme_tree") or []):
            tid = theme_id(source_id, index)
            note = theme_root / f"{book['theme_stems'][tid]}.md"
            write_note(out_dir, note, render_theme(asset, path, source_id, theme, index, book["theme_stems"][tid], book["argument_stems"], book["argument_titles"], book["chapter_stems"], book["chapter_titles"]))
            record(note, "theme", tid, clean(theme.get("theme")), [source_id])
        for chapter in book["chapters"]:
            chapter_id = str(chapter.get("chapter_id"))
            stem = book["chapter_stems"][chapter_id]
            note = chapter_root / f"{stem}.md"
            write_note(
                out_dir,
                note,
                render_chapter(
                    asset,
                    path,
                    source_id,
                    chapter,
                    stem,
                    book["chapter_source"]["sha256"],
                    book["argument_stems"],
                    book["argument_titles"],
                    book["theme_stems"],
                    {tid: clean(theme.get("theme")) for tid, theme in zip(book["theme_stems"], asset.get("theme_tree") or [])},
                    theme_by_argument,
                ),
            )
            record(note, "chapter", chapter_id, book["chapter_titles"][chapter_id], [source_id])
        for argument in asset.get("core_arguments") or []:
            argument_id = str(argument.get("argument_id"))
            theme = theme_by_argument.get(argument_id)
            theme_id_value = theme_id(source_id, (asset.get("theme_tree") or []).index(theme)) if theme else None
            note = argument_root / f"{book['argument_stems'][argument_id]}.md"
            _, text = render_argument(asset, path, source_id, argument, theme, book["theme_stems"].get(theme_id_value) if theme_id_value else None, book["concept_stems"], book["action_stems"], book["chapter_stems"], book["argument_stems"], book["argument_titles"])
            write_note(out_dir, note, text)
            record(note, "argument", argument_id, book["argument_titles"][argument_id], [source_id])
        for index, concept in enumerate(asset.get("key_concepts") or []):
            cid = concept_id(source_id, index)
            stem = book["concept_stems"][cid]
            note = concept_root / f"{stem}.md"
            write_note(out_dir, note, render_concept(asset, path, source_id, concept, index, stem, book["argument_stems"], book["argument_titles"], book["chapter_stems"]))
            record(note, "concept", cid, clean(concept.get("term")), [source_id])
        for index, action in enumerate(asset.get("action_guide") or []):
            aid = action_id(source_id, index)
            stem = book["action_stems"][aid]
            note = action_root / f"{stem}.md"
            write_note(out_dir, note, render_action(asset, path, source_id, action, index, stem, book["argument_stems"], book["argument_titles"], book["chapter_stems"]))
            record(note, "action", aid, clean(action_title(action)), [source_id])
        book_records.append(
            {
                "source_id": source_id,
                "mode": "single",
                "path": relative(path, repo_root),
                "asset_version": str((asset.get("metadata") or {}).get("asset_version") or "unknown"),
                "asset_sha256": sha256(path),
                "release": best_book_record.get("release"),
                "release_sha256": best_book_record.get("release_sha256"),
                "chapter_count": len(book["chapters"]),
            }
        )
        if book["chapter_source"]:
            chapter_source_records.append(
                {
                    "source_id": source_id,
                    "path": relative(book["chapter_source"]["path"], repo_root),
                    "sha256": book["chapter_source"]["sha256"],
                    "chapter_count": len(book["chapters"]),
                }
            )

    multi_source_records: List[Dict[str, Any]] = []
    for relation in multi_relations:
        multi = relation["asset"]
        path = relation["path"]
        source_ids = [str(source_id) for source_id in (multi.get("metadata") or {}).get("source_ids") or []]
        multi_root = out_dir / "multi"
        index_note = multi_root / f"{relation['stem']}.md"
        bridge_stems: Dict[str, str] = {}
        if len(books) > 1:
            bridge_stem = unique_stem("M0C 跨书概念对照")
            bridge_stems["BRIDGE"] = bridge_stem
            bridge_note = multi_root / f"{bridge_stem}.md"
            write_note(out_dir, bridge_note, render_concept_bridge(multi, path, bridge_stem, books))
            record(bridge_note, "concept_bridge", "BRIDGE", "跨书概念对照", source_ids)
        write_note(out_dir, index_note, render_multi_index(multi, path, relation["stem"], relation["consensus_stems"], relation["divergence_stems"], book_stems, bridge_stems))
        record(index_note, "multi_index", "MULTI", clean((multi.get("metadata") or {}).get("title")) or "多书整合", source_ids)
        for index, item in enumerate(multi.get("consensus_lib") or []):
            rid = f"M{index + 1:02d}"
            note = multi_root / f"{relation['consensus_stems'][rid]}.md"
            write_note(out_dir, note, render_multi_consensus(multi, path, item, index, relation["consensus_stems"][rid], book_stems, chapter_stems_by_source))
            record(note, "consensus", rid, clean(item.get("category")), source_ids)
        for index, item in enumerate(multi.get("divergence_list") or []):
            rid = f"D{index + 1:02d}"
            note = multi_root / f"{relation['divergence_stems'][rid]}.md"
            write_note(out_dir, note, render_multi_divergence(multi, path, item, index, relation["divergence_stems"][rid], book_stems, chapter_stems_by_source))
            record(note, "divergence", rid, clean(item.get("topic")), source_ids)
        multi_source_records.append(
            {
                "source_id": "MULTI",
                "mode": "multi",
                "path": relative(path, repo_root),
                "asset_version": str((multi.get("metadata") or {}).get("asset_version") or "unknown"),
                "asset_sha256": sha256(path),
            }
        )

    category_stem = unique_stem(f"00 {safe_stem(results_dir.name)} 总览")
    category_note = out_dir / f"{category_stem}.md"

    def current_counts() -> Dict[str, int]:
        mapping = {
            "book": "books",
            "theme": "themes",
            "argument": "arguments",
            "concept": "concepts",
            "action": "actions",
            "chapter": "chapters",
            "consensus": "consensus",
            "concept_bridge": "concept_bridges",
            "divergence": "divergences",
            "multi_index": "multi_indexes",
            "category": "categories",
            "dataview": "dataviews",
            "graph_guide": "graph_guides",
        }
        result: Dict[str, int] = {}
        for item in manifest_notes:
            key = mapping.get(str(item["type"]), str(item["type"]))
            result[key] = result.get(key, 0) + 1
        result["total"] = len(manifest_notes)
        return result

    pre_counts = current_counts()
    dataview_stem = unique_stem("90 Dataview 索引")
    dataview_note = out_dir / f"{dataview_stem}.md"
    write_note(out_dir, dataview_note, render_dataview(results_dir.name, pre_counts, generated_at))
    record(dataview_note, "dataview", "DATAVIEW", "Dataview 索引", [])
    graph_stem = unique_stem("99 Graph 视图")
    graph_note = out_dir / f"{graph_stem}.md"
    write_note(out_dir, graph_note, render_graph_guide(results_dir.name, list(GRAPH_GROUPS), ".obsidian/graph.json"))
    record(graph_note, "graph_guide", "GRAPH", "Graph 视图", [])
    graph_info = write_graph_config(out_dir)
    total_chapters = sum(len(book["chapters"]) for book in books)

    category_lines = [
        frontmatter(
            {
                "funnelread_type": "category",
                "category": results_dir.name,
                "generated_at": generated_at,
                "tags": ["funnelread/category", f"category/{results_dir.name}"],
            }
        ).rstrip(),
        "",
        f"# {safe_stem(results_dir.name)} · FunnelRead 知识库",
        "",
        "> [!info] 定位",
        "> 这份 vault 是 JSON 的可读/可链接投影。完整主张、全部 evidence 与审计字段以 JSON 为准。",
        "",
        "## 书籍",
    ]
    for book in books:
        category_lines.append(
            f"- {wikilink(book['book_stem'])} — {len(book['asset'].get('core_arguments') or [])} 个论点、"
            f"{len(book['chapters'])} 个章节"
        )
    if multi_relations:
        category_lines.extend(["", "## 跨书关系"])
        for relation in multi_relations:
            category_lines.append(f"- {wikilink(relation['stem'])}")
    category_lines.extend(
        [
            "",
            "## 工具",
            f"- {wikilink(dataview_stem)} — 按论点/章节/行动筛选。",
            f"- {wikilink(graph_stem)} — 颜色分组与图谱布局。",
            f"- 原文落点：{total_chapters} 个章节笔记，块 ID 形如 `S001-C003-P0001`。",
            "",
            "## 维护",
            "- 修改 JSON 后运行 `python scripts/render_vault.py --results-dir <results-dir>`；不要只改生成出来的笔记。",
            "- `.obsidian/graph.json` 由生成器合并；可在 Obsidian 里继续调整视图参数。",
        ]
    )
    personal_paths = build_personal_layer(out_dir, results_dir.name, books, multi_relations)
    category_lines.extend(
        [
            f"- {wikilink('00 我的书架')} — 读书状态与进度（你维护，不被覆盖）。",
            f"- {wikilink('01 我的批注')} — 自己的疑问、异议与案例。",
            f"- {wikilink('02 跨书 MOC')} — 按自己的问题串起多本书。",
        ]
    )
    write_note(out_dir, category_note, "\n".join(category_lines))
    record(category_note, "category", results_dir.name, f"{results_dir.name} 总览", [])

    counts = current_counts()
    manifest = {
        "schema_version": VAULT_SCHEMA,
        "generator": GENERATOR,
        "generator_version": GENERATOR_VERSION,
        "category": results_dir.name,
        "generated_at": generated_at,
        "source_assets": book_records + multi_source_records,
        "source_chapters": chapter_source_records,
        "graph": {
            "path": relative(graph_info["path"], out_dir),
            "color_groups": graph_info["groups"],
        },
        "best": (
            {
                "path": relative(best_path, repo_root),
                "sha256": sha256(best_path),
                "books": {
                    source_id: {
                        "release": best_book(best_data, source_id).get("release"),
                        "release_sha256": best_book(best_data, source_id).get("release_sha256"),
                    }
                    for source_id in book_stems
                },
            }
            if best_path
            else None
        ),
        "note_counts": counts,
        "notes": sorted(manifest_notes, key=lambda note: note["path"]),
        "personal_layer": {
            "path": PERSONAL_DIR,
            "policy": "user_owned_no_overwrite",
            "files": [relative(path, out_dir) for path in personal_paths],
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    prune_superseded_notes(out_dir, manifest)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True, help="results directory containing single/ and multi/")
    parser.add_argument("--out", type=Path, default=None, help="vault directory; defaults to <results-dir>/obsidian")
    args = parser.parse_args()
    results = args.results_dir.resolve()
    out = (args.out.resolve() if args.out else results / "obsidian")
    manifest = build_vault(results, out)
    print(f"vault={out} notes={manifest['note_counts']['total']} category={manifest['category']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
