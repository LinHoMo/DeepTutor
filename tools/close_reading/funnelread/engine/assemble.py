"""装配：把合并结果装配成 schema 1.3 单文本资产。

装配是确定性的：论点文本来自聚类首 claim（不新增主张），evidence 是原始 claim
逐字切片，``source_refs`` 自动补齐为 evidence 并集，``section_path`` 来自章标题，
``confidence`` 由引用的章节/段落分布反推（不靠模型自评）。
"""

from __future__ import annotations

import json
from typing import Dict, List, Optional

from funnelread.core.contract import ChapterDisposition, ReadingContract
from funnelread.core.ident import parse_ref

SCHEMA_VERSION = "1.3"


def _confidence_basis(refs: List[str]) -> str:
    """置信度依据：由引用的章节/段落分布反推，不靠模型自评。"""
    chapters = set()
    paragraphs = set()
    for ref in refs:
        parsed = parse_ref(ref)
        if parsed["kind"] == "paragraph":
            chapters.add(parsed["chapter"])
            for n in range(parsed["start"], parsed["end"] + 1):
                paragraphs.add((parsed["chapter"], n))
    return (f"引用 {len(refs)} 个锚点，覆盖 {len(chapters)} 章、{len(paragraphs)} 个不同段落；"
            f"高置信要求跨章且≥2 个不同段落。")


def _confidence(refs: List[str]) -> str:
    chapters = set()
    paragraphs = set()
    for ref in refs:
        parsed = parse_ref(ref)
        if parsed["kind"] == "paragraph":
            chapters.add(parsed["chapter"])
            for n in range(parsed["start"], parsed["end"] + 1):
                paragraphs.add((parsed["chapter"], n))
    if len(chapters) >= 2 and len(paragraphs) >= 2:
        return "高"
    if len(paragraphs) >= 2:
        return "中"
    return "低"


def _section_path(chapter_headings: Dict[str, str], refs: List[str]) -> List[str]:
    chapters = []
    for ref in refs:
        parsed = parse_ref(ref)
        if parsed["kind"] == "paragraph" and parsed["chapter"] not in chapters:
            chapters.append(parsed["chapter"])
    return [chapter_headings.get(cid, cid) for cid in chapters] or ["正文"]


def assemble_asset(
    source_id: str,
    title: str,
    merged: Dict,
    chapter_headings: Dict[str, str],
    *,
    contract: ReadingContract,
    dispositions: List[ChapterDisposition],
    claim_counts: Optional[Dict[str, int]] = None,
    reader_status: str = "not_tested",
    missing_information: Optional[List[str]] = None,
    reader_name: str = "deterministic",
    source_backend: str = "",
    source_known_gaps: Optional[List[str]] = None,
    source_text_length: Optional[int] = None,
) -> Dict:
    """装配 schema 1.3 资产。``merged`` 来自 ``engine.merge.merge_briefs``。

    ``source_backend`` 决定 ``extraction_status``（见 ``engine.source_status``）：
    只有本地纯文本能声称 ``complete``，PDF/OCR/EPUB/网页等一律 ``unknown``——
    "提取跑完了"不等于"拿到全文了"。缺省 ``""`` 按未知后端处理（保守）。
    """
    from funnelread.engine.source_status import describe, status_for_backend

    extraction_status = status_for_backend(
        source_backend,
        known_gaps=source_known_gaps,
        text_length=source_text_length,
    )
    # R6：unknown/partial 必须在 missing_information 里留下可读说明。
    # 不确定性要被显式建模，不能只躺在一个枚举值里。
    disclosed = list(missing_information or [])
    if extraction_status in ("unknown", "partial", "insufficient"):
        note = f"来源状态 {extraction_status}：{describe(extraction_status)}"
        if source_backend:
            note += f"（提取后端：{source_backend}）"
        disclosed.append(note)
    arguments = []
    for cluster in merged.get("clusters", []):
        union = _dedupe(cluster.get("source_refs", []))
        evidence = [{"claim": ev["claim"], "source_refs": list(ev.get("source_refs", []))}
                     for ev in cluster.get("evidence", [])]
        stype = cluster.get("statement_type", "原文主张")
        argument = {
            "argument_id": f"{source_id}-{cluster['argument_id']}",
            "argument": cluster["argument"],
            "evidence": evidence,
            "source_refs": union,
            "statement_type": stype,
            "confidence": _confidence(union),
            "confidence_basis": _confidence_basis(union),
            "section_path": _section_path(chapter_headings, union),
        }
        if stype in ("综合归纳", "解读"):
            argument["basis_refs"] = list(union)
        arguments.append(argument)

    argument_ids = [a["argument_id"] for a in arguments]
    theme_tree = []
    for theme in merged.get("themes", []):
        member_args = [a["argument_id"] for a in arguments if theme in a["section_path"]]
        member_chapters = sorted({_first_chapter(a["source_refs"]) for a in arguments
                                 if a["argument_id"] in member_args and _first_chapter(a["source_refs"])})
        refs = [r for a in arguments if a["argument_id"] in member_args for r in a["source_refs"]]
        theme_tree.append({
            "theme": theme,
            "summary": theme,
            "chapter_ids": member_chapters,
            "argument_ids": member_args,
            "source_refs": _dedupe(refs)[:6],
        })

    chapters_with_text = {cid: 1 for cid in chapter_headings}
    cited = {_first_chapter(r) for a in arguments for r in a["source_refs"] if _first_chapter(r)}
    citation_coverage = {
        "chapters_with_text": len(chapters_with_text),
        "chapters_cited": len(cited & set(chapters_with_text)),
        "cited_ratio": round(len(cited & set(chapters_with_text)) / max(1, len(chapters_with_text)), 4),
        "uncited_chapters": sorted(set(chapters_with_text) - cited),
    }

    actions = _dedupe_items(merged.get("actions", []))
    boundaries = _dedupe_items(merged.get("boundaries", []))
    concepts = _dedupe_items(merged.get("concepts", []))
    all_refs = _dedupe([r for a in arguments for r in a["source_refs"]])

    asset = {
        "schema_version": SCHEMA_VERSION,
        "mode": "single",
        "metadata": {
            "title": title,
            "source_ids": [source_id],
            "text_type": "book",
            "extraction_status": extraction_status,
            "missing_information": disclosed,
            "reader_status": reader_status,
            "reader": reader_name,
            "reading_contract": {
                **contract.to_dict(),
                "chapter_disposition_file": "reading/chapter-disposition.json",
            },
            "citation_coverage": citation_coverage,
        },
        "core_topic": {
            "question": merged.get("core_question", title),
            "conclusion": arguments[0]["argument"] if arguments else "",
            "source_refs": arguments[0]["source_refs"][:5] if arguments else [],
        },
        "logic_framework": [
            {"step": f"{i + 1}", "title": a.get("action", "")[:30], "summary": a.get("action", ""),
             "source_refs": a.get("source_refs", [])}
            for i, a in enumerate(actions[:8])
        ] or [{"step": "1", "title": "阅读", "summary": "本书暂无行动步骤。",
               "source_refs": all_refs[:3]}],
        "audience": {"target_readers": ["本书主题的读者"], "problems_solved": []},
        "core_arguments": arguments,
        "key_concepts": [
            {"term": c.get("term", ""), "definition": c.get("definition", ""),
             "source_refs": c.get("source_refs", [])}
            for c in concepts[:20]
        ] or [{"term": title, "definition": "见核心论点。", "source_refs": all_refs[:1]}],
        "theme_tree": theme_tree,
        "action_guide": [
            {"step": f"{i + 1}", "action": a.get("action", ""), "basis": "原文方法",
             "prerequisites": a.get("prerequisites", []), "notes": "",
             "source_refs": a.get("source_refs", [])}
            for i, a in enumerate(actions[:12])
        ],
        "ai_usage": {
            "applicable_scenarios": [],
            "prerequisites": [],
            "reasoning_boundaries": ["只忠实概括原文，不输出实操建议。"],
            "complementary_contexts": [],
        },
        "application_boundary": {
            "assumptions": [],
            "applicable_contexts": [],
            "excluded_contexts": ["个性化实操建议"],
            "source_refs": all_refs[:3],
        },
        "limitations": [
            {"issue": b.get("issue", ""), "type": b.get("type", "局限"),
             "source_refs": b.get("source_refs", [])}
            for b in boundaries[:12]
        ],
        "interpretations": [],
    }
    return asset


def _first_chapter(refs) -> Optional[str]:
    if isinstance(refs, str):
        parsed = parse_ref(refs)
        return parsed.get("chapter") if parsed["kind"] == "paragraph" else None
    for ref in refs or []:
        parsed = parse_ref(ref)
        if parsed["kind"] == "paragraph":
            return parsed["chapter"]
    return None


def _dedupe(items: List[str]) -> List[str]:
    seen = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _dedupe_items(items: List[Dict]) -> List[Dict]:
    seen: List[str] = []
    result: List[Dict] = []
    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.append(key)
            result.append(item)
    return result
