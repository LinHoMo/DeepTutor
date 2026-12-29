#!/usr/bin/env python3
"""Render a human-first report from a FunnelRead JSON asset.

The JSON asset remains the single source of truth. This renderer only projects
the fields that a human reader needs first: a 30-second summary, an argument
map, theme sections, short argument cards, actions, boundaries and an audit
appendix. Full evidence quotes stay in the JSON; the report keeps all anchor
IDs and a short, collapsed excerpt.

Usage:
    python scripts/render_report.py --asset <asset.json> --out <report.md>
    python scripts/render_report.py --results-dir <results-dir> --all
"""

from __future__ import annotations

from lib.source_registry import asset_files  # noqa: E402

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.reading_view import (  # noqa: E402
    balance_quotes as balance_display_quotes,
    boundary_view,
    detail,
    evidence_view,
    key_points,
    prose,
    short_label,
)

PROJECTION = "report-v1"
RENDERER_VERSION = "2"
# GitHub 风格 slug：去掉标点（保留字母/数字/下划线/中文），空格转连字符。
_SLUG_STRIP = re.compile(r"[^\w\- ]", re.UNICODE)


def heading_slug(text: Any, seen: Optional[Dict[str, int]] = None) -> str:
    """Markdown 标题锚点：`S002-A01 先算清能亏多少` → `s002-a01-先算清能亏多少`。

    与 GitHub 的 slug 规则一致（小写、去标点、空格转连字符、中文保留）；
    传入 seen 时按 GitHub 规则给重复标题追加 -1/-2，保证目录链接落到正确的 H3。
    """
    value = _SLUG_STRIP.sub("", clean(text).lower()).strip()
    slug = value.replace(" ", "-")
    if seen is None:
        return slug
    count = seen.get(slug, 0)
    seen[slug] = count + 1
    return slug if count == 0 else f"{slug}-{count}"


def sha256(path: Path) -> str:
    """唯一实现：lib.asset_metrics -> funnelread.core.store（大写、流式）。"""
    import sys
    for _parent in Path(__file__).resolve().parents:
        if (_parent / "lib" / "asset_metrics.py").is_file():
            if str(_parent) not in sys.path:
                sys.path.insert(0, str(_parent))
            break
    from lib.asset_metrics import sha256_file
    return sha256_file(path)

def yaml_scalar(value: Any) -> str:
    """JSON strings are valid YAML scalars; this keeps Chinese readable."""
    return json.dumps(str(value), ensure_ascii=False)


def clean(text: Any) -> str:
    """可读文本入口：先做展示级清洗，再压平空白。绝不修改 JSON 资产。"""
    return prose(text)


def balance_quotes(text: str) -> str:
    """Only fixes display text; never changes the JSON asset."""
    return balance_display_quotes(text)


def truncate(text: Any, limit: int = 120) -> str:
    value = clean(text)
    if len(value) <= limit:
        return balance_quotes(value)
    return balance_quotes(value[: max(0, limit - 1)].rstrip() + "…")


def first_sentence(text: Any, limit: int = 100) -> str:
    value = clean(text)
    for mark in ("。", "！", "？", "；"):
        if mark in value:
            value = value.split(mark, 1)[0] + mark
            break
    return truncate(value, limit)


def refs_text(refs: Iterable[str]) -> str:
    return "、".join(str(ref) for ref in refs if str(ref).strip())


def pick_claims(evidence: List[Dict[str, Any]], count: int = 2) -> List[str]:
    """Prefer informative claims over one-line fragments, preserving order."""
    claims = [clean(item.get("claim")) for item in evidence if clean(item.get("claim"))]
    if not claims:
        return []
    chosen = [claim for claim in claims if len(claim) >= 30][:count]
    if len(chosen) < count:
        for claim in claims:
            if claim not in chosen:
                chosen.append(claim)
            if len(chosen) >= count:
                break
    return chosen[:count]


def display_of(argument: Dict[str, Any]) -> Dict[str, Any]:
    display = argument.get("display")
    return display if isinstance(display, dict) else {}


def argument_title(argument: Dict[str, Any]) -> str:
    title = clean(display_of(argument).get("title"))
    if title:
        return short_label(title, 18)
    return short_label(argument.get("argument"), 18)


def argument_summary(argument: Dict[str, Any]) -> str:
    summary = clean(display_of(argument).get("summary"))
    if summary:
        return summary
    return first_sentence(argument.get("argument"), 80)


def argument_heading(argument: Dict[str, Any]) -> str:
    """H3 标题文本；目录锚点与正文标题共用同一字符串，slug 才不会对不上。"""
    return f"{argument.get('argument_id') or 'UNKNOWN'} {argument_title(argument)}"


def argument_headings(asset: Dict[str, Any]) -> Dict[str, str]:
    """按正文出现顺序收集 H3：theme_sections 只渲染主题内的论点。"""
    arguments = {str(item.get("argument_id")): item for item in asset.get("core_arguments") or []}
    headings: Dict[str, str] = {}
    for theme in asset.get("theme_tree") or []:
        for argument_id in theme.get("argument_ids") or []:
            argument = arguments.get(str(argument_id))
            if argument is not None and str(argument_id) not in headings:
                headings[str(argument_id)] = argument_heading(argument)
    return headings


def theme_index(asset: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for theme in asset.get("theme_tree") or []:
        for argument_id in theme.get("argument_ids") or []:
            result[str(argument_id)] = theme
    return result


def infer_category(asset_path: Path) -> str:
    """Resolve the results-directory name whether the asset is a delivery copy or a snapshot."""
    parts = asset_path.resolve().parts
    for marker in ("single", "reanalysis"):
        if marker in parts:
            index = parts.index(marker)
            if index > 0:
                return parts[index - 1]
    return asset_path.parent.parent.name or "general"


def frontmatter(asset: Dict[str, Any], asset_path: Path, source_id: str) -> List[str]:
    meta = asset.get("metadata") or {}
    coverage = meta.get("citation_coverage") or {}
    contract = meta.get("reading_contract") or {}
    arguments = asset.get("core_arguments") or []
    category = infer_category(asset_path)
    tags = ["funnelread/report", f"book/{source_id}", f"category/{category}"]
    lines = [
        "---",
        f"funnelread_projection: {PROJECTION}",
        "mode: single",
        f"source_id: {source_id}",
        f"asset_version: {yaml_scalar(meta.get('asset_version', 'unknown'))}",
        f"schema_version: {yaml_scalar(asset.get('schema_version', 'unknown'))}",
        f"asset_sha256: {yaml_scalar(sha256(asset_path))}",
        f"title: {yaml_scalar(meta.get('title', ''))}",
        f"scope: {yaml_scalar(contract.get('scope', 'unknown'))}",
        f"reader_status: {yaml_scalar(meta.get('reader_status', 'not_tested'))}",
        f"chapters_cited: {int(coverage.get('chapters_cited') or 0)}",
        f"chapters_with_text: {int(coverage.get('chapters_with_text') or 0)}",
        f"argument_count: {len(arguments)}",
        f"concept_count: {len(asset.get('key_concepts') or [])}",
        f"action_count: {len(asset.get('action_guide') or [])}",
        f"limitation_count: {len(asset.get('limitations') or [])}",
        f"renderer: {yaml_scalar(RENDERER_VERSION)}",
        f"tags: [{', '.join(yaml_scalar(tag) for tag in tags)}]",
        "---",
        "",
    ]
    return lines


def reading_boundary(asset: Dict[str, Any]) -> List[str]:
    meta = asset.get("metadata") or {}
    contract = meta.get("reading_contract") or {}
    coverage = meta.get("citation_coverage") or {}
    scope = str(contract.get("scope") or "unknown")
    cited = int(coverage.get("chapters_cited") or 0)
    total = int(coverage.get("chapters_with_text") or 0)
    ratio = float(coverage.get("cited_ratio") or 0)
    reader = str(meta.get("reader_status") or "not_tested")
    # R6：来源完整性状态必须出现在边界行里。unknown 下即使门禁通过，
    # 也不得断言取得了原始来源全文——这条不能只躺在 JSON 里。
    source = str(meta.get("extraction_status") or "unknown")
    remaining = max(0, total - cited)
    if scope == "full":
        scope_line = (
            f"> full 范围：{total} 个有正文章节全部读并逐章处置，其中 {cited} 章被论点直接引用"
            f"（{ratio * 100:.2f}%），其余 {remaining} 章作为背景或排除。"
        )
    else:
        targets = contract.get("target_chapters") or []
        scope_line = (
            f"> {scope} 范围：目标章节 {len(targets)} 个全部读；范围外章节逐章标"
            " `not_read` / `inherited_unverified` 并说明理由，不冒充全书读完。"
        )
    token = (
        f"[READING-BOUNDARY] scope={scope} chapters={cited}/{total} ratio={ratio:.4f} "
        f"reader={reader} source={source}"
    )
    visible_scope = scope_line.lstrip("> ").replace("`", "")
    return [
        "> [!info]- 阅读边界（展开核对）",
        f"> {visible_scope}",
        f"> 读者状态：{reader}；工程门禁通过不等于真人盲评通过。",
        f"> 来源状态：{_source_sentence(source)}",
        "",
        f"<!-- funnelread:boundary {token} -->",
        "",
    ]


def _source_sentence(source: str) -> str:
    """来源状态的人话解释（与 engine.source_status.describe 同口径）。"""
    return {
        "complete": "完整（取得的文本与本地纯文本逐字节一致）。",
        "partial": "不完整（已登记具体缺口，未读部分不冒充读过）。",
        "unknown": "完整性未确认——提取已完成，但不能断言拿到了原始全文；门禁通过不改变这一点。",
        "insufficient": "内容不足（正文过短或为空）。",
    }.get(source, "未知。")


def thirty_seconds(asset: Dict[str, Any]) -> List[str]:
    topic = asset.get("core_topic") or {}
    framework = asset.get("logic_framework") or []
    boundary = asset.get("application_boundary") or {}
    lines = ["## 30 秒版", ""]
    question = clean(topic.get("question"))
    conclusion = first_sentence(topic.get("conclusion"), 110)
    if question:
        lines.append(f"- **本书回答**：{question}")
    if conclusion:
        lines.append(f"- **核心结论**：{conclusion}")
    if framework:
        steps = " → ".join(
            f"{step.get('step')}. {clean(step.get('title'))}" for step in framework[:4]
        )
        lines.append(f"- **逻辑框架**：{steps}")
    excluded = boundary.get("excluded_contexts") or []
    if excluded:
        lines.append(f"- **不要用来回答**：{clean(excluded[0])}")
    # R7：来源完整性是读者最该先知道的一条——它决定结论能不能外推到原书。
    meta = asset.get("metadata") or {}
    source = str(meta.get("extraction_status") or "")
    if source:
        lines.append(f"- **来源**：{_source_sentence(source)}")
    lines.append("")
    return lines


def argument_map(asset: Dict[str, Any]) -> List[str]:
    """论点目录：短标题做成锚链接，手机上点一下就跳到对应论点卡。

    列表而不是 4 列表格：竖屏最多 3 列常显，主题名与置信度跟在标题后面。
    """
    themes = theme_index(asset)
    seen: Dict[str, int] = {}
    slugs = {argument_id: heading_slug(heading, seen) for argument_id, heading in argument_headings(asset).items()}
    lines = ["## 论点地图", ""]
    for argument in asset.get("core_arguments") or []:
        argument_id = str(argument.get("argument_id"))
        title = argument_title(argument).replace("[", "\\[").replace("]", "\\]")
        theme = themes.get(argument_id, {}).get("theme", "未归类")
        slug = slugs.get(argument_id)
        label = f"[{title}](#{slug})" if slug else title
        lines.append(f"- {label} — {clean(theme)} · {clean(argument.get('confidence'))}")
    lines.append("")
    return lines


def argument_card(argument: Dict[str, Any]) -> List[str]:
    """三层论点卡：门面常显、验证折叠、机器锚点隐藏。

    门禁契约：`### <argument_id> <title>` 与 `<!-- funnelread:refs ... -->` 必须保留，
    否则 check_report_consistency 的 ID/引用对账会失败。
    """
    argument_id = str(argument.get("argument_id") or "UNKNOWN")
    evidence = evidence_view(argument)
    all_refs = argument.get("source_refs") or []
    points = key_points(argument)
    lines = [
        f"### {argument_heading(argument)}",
        "",
        f"*{clean(argument.get('statement_type'))} · {clean(argument.get('confidence'))} · {len(evidence)} 条证据*",
        "",
        "> [!summary] 一句话",
        f"> {argument_summary(argument)}",
        "",
        "**要点**",
    ]
    lines.extend(f"- {point}" for point in points) if points else lines.append("- 见下方完整主张与证据。")
    lines.extend(["", "**边界**", f"- {boundary_view(argument)}"])
    lines.extend(
        [
            "",
            f"> [!quote]- 证据与出处（{len(evidence)} 条 · 展开核对）",
        ]
    )
    audit_slug = heading_slug("审计附录")
    if evidence:
        for item in evidence:
            # 通用 Markdown 没有 vault 的块链接：锚点编号保留行内代码，
            # 后面补一个可跳转形式，落到审计附录的出处定位。
            refs = "、".join(f"`{ref}`" for ref in item["source_refs"]) or "锚点见论点级引用"
            lines.append(f"> - {item['claim']} — {refs} [出处](#{audit_slug})")
    else:
        lines.append("> - 本论点未登记逐条证据；不得把摘要当原文。")
    lines.extend(
        [
            "",
            "> [!note]- 完整主张（展开读）",
            f"> {detail(argument.get('argument'), 500)}",
        ]
    )
    # Hidden machine block: humans do not see it; the projection gate parses it
    # to keep every top-level source_ref without cluttering the reading flow.
    lines.extend(["", f"<!-- funnelread:refs {argument_id} {' '.join(str(ref) for ref in all_refs)} -->", ""])
    return lines


def theme_sections(asset: Dict[str, Any]) -> List[str]:
    arguments = {str(a.get("argument_id")): a for a in asset.get("core_arguments") or []}
    lines: List[str] = []
    for index, theme in enumerate(asset.get("theme_tree") or [], start=1):
        name = clean(theme.get("theme")) or f"主题 {index}"
        lines.extend([f"## 主题 {index}｜{name}", ""])
        summary = clean(theme.get("summary"))
        if summary:
            lines.extend([f"> {summary}", ""])
        for argument_id in theme.get("argument_ids") or []:
            argument = arguments.get(str(argument_id))
            if argument:
                lines.extend(argument_card(argument))
    return lines


def concept_section(asset: Dict[str, Any]) -> List[str]:
    concepts = asset.get("key_concepts") or []
    if not concepts:
        return []
    # 手机竖屏：2 列表格的定义列近 100 半角宽，每格要折 4–5 行；列表更耐窄屏。
    # 门禁 check_report_consistency.concept_count 同时接受表格行与 `- **术语**：` 列表。
    lines = ["## 关键概念", ""]
    for concept in concepts:
        lines.append(f"- **{clean(concept.get('term'))}**：{truncate(concept.get('definition'), 100)}")
    lines.append("")
    return lines


def action_section(asset: Dict[str, Any]) -> List[str]:
    actions = asset.get("action_guide") or []
    if not actions:
        return []
    lines = ["## 落地指南", ""]
    for action in actions:
        lines.append(
            f"{action.get('step')}. **{clean(action.get('action'))}**"
            f"【{clean(action.get('basis'))}】"
        )
        prerequisites = action.get("prerequisites") or []
        if prerequisites:
            lines.append(f"   - 前置：{'；'.join(clean(item) for item in prerequisites)}")
    lines.append("")
    return lines


def ai_usage_section(asset: Dict[str, Any]) -> List[str]:
    usage = asset.get("ai_usage") or {}
    lines = ["## AI 使用规则", ""]
    for label, key in (
        ("适用场景", "applicable_scenarios"),
        ("调用前提", "prerequisites"),
        ("推理边界", "reasoning_boundaries"),
        ("搭配场景", "complementary_contexts"),
    ):
        values = usage.get(key) or []
        if values:
            lines.append(f"- **{label}**：{'；'.join(clean(item) for item in values)}。")
    lines.append("")
    return lines


def boundary_section(asset: Dict[str, Any]) -> List[str]:
    boundary = asset.get("application_boundary") or {}
    lines = ["## 边界与局限", ""]
    assumptions = boundary.get("assumptions") or []
    if assumptions:
        lines.append("**成立前提**")
        lines.extend(f"- {clean(item)}" for item in assumptions)
        lines.append("")
    lines.append(f"**适用场景**：{'、'.join(clean(item) for item in boundary.get('applicable_contexts') or [])}。")
    lines.append("")
    lines.append(f"**排除场景**：{'、'.join(clean(item) for item in boundary.get('excluded_contexts') or [])}。")
    lines.append("")
    limitations = asset.get("limitations") or []
    if limitations:
        lines.append("**局限、争议与风险**")
        for index, item in enumerate(limitations, start=1):
            lines.append(f"{index}. **{clean(item.get('type'))}**：{clean(item.get('issue'))}")
        lines.append("")
    interpretations = asset.get("interpretations") or []
    if interpretations:
        lines.append("**解读**")
        for index, item in enumerate(interpretations, start=1):
            lines.append(f"{index}. {clean(item.get('content'))}")
        lines.append("")
    return lines


def audit_section(asset: Dict[str, Any], asset_path: Path, source_id: str) -> List[str]:
    meta = asset.get("metadata") or {}
    arguments = asset.get("core_arguments") or []
    evidence_count = sum(len(a.get("evidence") or []) for a in arguments)
    ref_count = sum(len(a.get("source_refs") or []) for a in arguments)
    # 6 列表格在手机上要横向滚动，section_path 更是长单元格：整段收进折叠 callout，
    # 逐条改成列表，位置单独一行。
    lines = [
        "## 审计附录",
        "",
        f"> [!info]- 逐条核对（{len(arguments)} 条论点 · 展开核对）",
    ]
    for argument in arguments:
        lines.append(
            f"> - `{argument.get('argument_id')}`：{clean(argument.get('statement_type'))}"
            f" · {clean(argument.get('confidence'))}"
            f" · evidence {len(argument.get('evidence') or [])}"
            f" · 锚点 {len(argument.get('source_refs') or [])}"
        )
        section_path = " / ".join(clean(item) for item in argument.get("section_path") or [])
        if section_path:
            lines.append(f">   - 位置：{section_path}")
    lines.append("> 锚点编号在 vault 的章节笔记里可以直接点开；完整字段以 JSON 为准。")
    lines.extend(
        [
            "",
            f"- 资产：`{source_id}`，`{meta.get('asset_version', 'unknown')}`，schema `{asset.get('schema_version')}`。",
            f"- 资产 SHA256：`{sha256(asset_path)}`。",
            f"- 论点 {len(arguments)} 条；evidence {evidence_count} 条；顶层锚点 {ref_count} 个。",
            "- 完整 evidence、引用与字段以 JSON 为准；本报告不替代 JSON，也不作为人工盲评证据。",
            "",
        ]
    )
    change = meta.get("change_summary") or []
    if change:
        lines.append("**本版变更**")
        lines.extend(f"- {clean(item)}" for item in change[:3])
        lines.append("")
    return lines


def multi_frontmatter(asset: Dict[str, Any], asset_path: Path) -> List[str]:
    meta = asset.get("metadata") or {}
    documents = asset.get("documents") or []
    selected = [argument for doc in documents for argument in doc.get("core_arguments") or []]
    source_ids = [str(item) for item in meta.get("source_ids") or []]
    lines = [
        "---",
        f"funnelread_projection: {PROJECTION}",
        "mode: multi",
        "source_id: MULTI",
        f"source_ids: [{', '.join(yaml_scalar(item) for item in source_ids)}]",
        f"asset_version: {yaml_scalar(meta.get('asset_version', 'unknown'))}",
        f"schema_version: {yaml_scalar(asset.get('schema_version', 'unknown'))}",
        f"asset_sha256: {yaml_scalar(sha256(asset_path))}",
        f"title: {yaml_scalar(meta.get('title', ''))}",
        f"document_count: {len(documents)}",
        f"argument_count: {len(selected)}",
        f"concept_count: {sum(len(doc.get('key_concepts') or []) for doc in documents)}",
        f"action_count: {len(asset.get('action_guide') or [])}",
        f"limitation_count: {len(asset.get('limitations') or [])}",
        f"consensus_count: {len(asset.get('consensus_lib') or [])}",
        f"divergence_count: {len(asset.get('divergence_list') or [])}",
        f"renderer: {yaml_scalar(RENDERER_VERSION)}",
        f"tags: [{', '.join(yaml_scalar(tag) for tag in ('funnelread/report', 'mode/multi', 'category/' + infer_category(asset_path)))}]",
        "---",
        "",
    ]
    return lines


def multi_boundary(asset: Dict[str, Any]) -> List[str]:
    meta = asset.get("metadata") or {}
    docs = asset.get("documents") or []
    selected = sum(len(doc.get("core_arguments") or []) for doc in docs)
    total = int((meta.get("selection") or {}).get("total_source_arguments") or selected)
    return [
        "> [!info] 多书投影边界",
        f"> [MULTI-BOUNDARY] sources={len(docs)} selected_arguments={selected}/{total} "
        "release=not_in_best",
        "> 本报告是派生整合层：选录论点逐字取自单书资产，完整证据与审计仍以单书 JSON 为准。",
        "",
    ]


def multi_documents_section(asset: Dict[str, Any]) -> List[str]:
    documents = asset.get("documents") or []
    if not documents:
        return []
    # 手机窄屏：3 列表格改列表，来源/标题/条数一行读完，不用横向滚动。
    lines = ["## 全景与文本清单", ""]
    for doc in documents:
        lines.append(
            f"- **{clean(doc.get('source_id'))}**《{clean(doc.get('title'))}》："
            f"选录论点 {len(doc.get('core_arguments') or [])} 条"
        )
    lines.append("")
    return lines


def multi_category_section(asset: Dict[str, Any]) -> List[str]:
    categories = asset.get("category_list") or []
    if not categories:
        return []
    # 同上：特征列常近百字，表格里要折 4–5 行；列表更适合手机。
    lines = ["## 分类聚类", ""]
    for item in categories:
        sources = "、".join(clean(source_id) for source_id in item.get("source_ids") or [])
        lines.append(f"- **{clean(item.get('category'))}**：{truncate(item.get('characteristics'), 100)}（来源：{sources}）")
    lines.append("")
    return lines


def multi_argument_section(asset: Dict[str, Any]) -> List[str]:
    documents = asset.get("documents") or []
    total = sum(len(doc.get("core_arguments") or []) for doc in documents)
    lines = [f"## 选录论点（{total} 条）", ""]
    for doc in documents:
        for argument in doc.get("core_arguments") or []:
            lines.extend(argument_card(argument))
    return lines


def multi_consensus_section(asset: Dict[str, Any]) -> List[str]:
    items = asset.get("consensus_lib") or []
    if not items:
        return []
    lines = ["## 共识与互补", ""]
    for index, item in enumerate(items, start=1):
        lines.extend([f"### 共识 {index}｜{clean(item.get('category'))}", ""])
        lines.extend([clean(item.get("consensus")), ""])
        points = item.get("complementary_points") or []
        if points:
            lines.append("**互补点**")
            lines.extend(f"- {clean(point)}" for point in points)
            lines.append("")
        lines.append(
            "来源：" + "、".join(f"`{clean(ref)}`" for ref in item.get("source_refs") or [])
        )
        lines.append("")
    return lines


def multi_divergence_section(asset: Dict[str, Any]) -> List[str]:
    items = asset.get("divergence_list") or []
    if not items:
        return []
    lines = ["## 分歧与叠加", ""]
    for index, item in enumerate(items, start=1):
        lines.extend([f"### 分歧 {index}｜{clean(item.get('topic'))}", ""])
        for position in item.get("positions") or []:
            source_ids = "、".join(clean(source_id) for source_id in position.get("source_ids") or [])
            lines.extend([f"**{source_ids or '未标注来源'}**", "", clean(position.get("position")), ""])
            arguments = position.get("arguments") or []
            if arguments:
                lines.extend(f"- {clean(argument)}" for argument in arguments)
                lines.append("")
        agreements = item.get("agreement") or []
        if agreements:
            lines.extend(["**共同点**", *[f"- {clean(value)}" for value in agreements], ""])
        differences = item.get("context_differences") or []
        if differences:
            lines.extend(["**语境差异**", *[f"- {clean(value)}" for value in differences], ""])
        lines.extend([f"**证据评估**：{clean(item.get('evidence_assessment'))}", ""])
    return lines


def multi_framework_section(asset: Dict[str, Any]) -> List[str]:
    framework = (asset.get("integrated_framework") or {}).get("logic_framework") or []
    if not framework:
        return []
    lines = ["## 整合框架", ""]
    for step in framework:
        lines.append(
            f"{step.get('step')}. **{clean(step.get('title'))}**：{clean(step.get('summary'))}"
        )
    lines.append("")
    return lines


def multi_audit_section(asset: Dict[str, Any], asset_path: Path) -> List[str]:
    docs = asset.get("documents") or []
    arguments = [argument for doc in docs for argument in doc.get("core_arguments") or []]
    lines = [
        "## 审计附录",
        "",
        f"> [!info]- 逐条核对（{len(arguments)} 条选录论点 · 展开核对）",
    ]
    for doc in docs:
        for argument in doc.get("core_arguments") or []:
            lines.append(
                f"> - `{clean(doc.get('source_id'))}` / `{argument.get('argument_id')}`："
                f"{clean(argument.get('statement_type'))} · {clean(argument.get('confidence'))}"
                f" · evidence {len(argument.get('evidence') or [])}"
                f" · 锚点 {len(argument.get('source_refs') or [])}"
            )
    lines.append("> 完整字段以各单书 JSON 为准。")
    lines.extend(
        [
            "",
            f"- 多书资产 {len(docs)} 个来源，选录论点 {len(arguments)} 条；不替代单书 JSON。",
            f"- 资产 SHA256：`{sha256(asset_path)}`。",
            "- 多书报告不属于 `best.json` 发布链；完整的单书证据见各书 `report-v1`。",
            "",
        ]
    )
    return lines


def render_multi(asset: Dict[str, Any], asset_path: Path) -> str:
    meta = asset.get("metadata") or {}
    framework = asset.get("integrated_framework") or {}
    lines: List[str] = []
    lines.extend(multi_frontmatter(asset, asset_path))
    lines.append(f"# {clean(meta.get('title')) or '多书整合'}")
    lines.append("")
    topic = clean(framework.get("core_topic"))
    if topic:
        lines.extend(["> [!abstract] 整合问题", f"> {topic}", ""])
    lines.extend(multi_boundary(asset))
    lines.extend(["## 30 秒版", ""])
    if topic:
        lines.append(f"- **整合问题**：{topic}")
    steps = framework.get("logic_framework") or []
    if steps:
        lines.append(
            "- **决策框架**：" + " → ".join(f"{step.get('step')}. {clean(step.get('title'))}" for step in steps[:7])
        )
    lines.append("")
    lines.extend(multi_documents_section(asset))
    lines.extend(multi_category_section(asset))
    lines.extend(multi_argument_section(asset))
    lines.extend(multi_consensus_section(asset))
    lines.extend(multi_divergence_section(asset))
    lines.extend(multi_framework_section(asset))
    lines.extend(action_section(asset))
    lines.extend(boundary_section(asset))
    lines.extend(ai_usage_section(asset))
    lines.extend(multi_audit_section(asset, asset_path))
    return "\n".join(lines).rstrip() + "\n"


def render(asset: Dict[str, Any], asset_path: Path) -> str:
    if asset.get("mode") == "single":
        return render_single(asset, asset_path)
    if asset.get("mode") == "multi":
        return render_multi(asset, asset_path)
    raise ValueError(f"unsupported asset mode: {asset.get('mode')!r}")


def render_single(asset: Dict[str, Any], asset_path: Path) -> str:
    if asset.get("mode") != "single":
        raise ValueError("render_single requires a single asset")
    meta = asset.get("metadata") or {}
    source_id = str((meta.get("source_ids") or ["S000"])[0])
    lines: List[str] = []
    lines.extend(frontmatter(asset, asset_path, source_id))
    lines.append(f"# {clean(meta.get('title')) or 'FunnelRead 精读'}")
    lines.append("")
    topic = asset.get("core_topic") or {}
    if topic.get("conclusion"):
        lines.extend(["> [!abstract] 一句话", f"> {first_sentence(topic.get('conclusion'), 120)}", ""])
    lines.extend(reading_boundary(asset))
    lines.extend(thirty_seconds(asset))
    lines.extend(argument_map(asset))
    lines.extend(theme_sections(asset))
    lines.extend(concept_section(asset))
    lines.extend(action_section(asset))
    lines.extend(ai_usage_section(asset))
    lines.extend(boundary_section(asset))
    lines.extend(audit_section(asset, asset_path, source_id))
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset", type=Path, default=None, help="single asset JSON")
    parser.add_argument("--out", type=Path, default=None, help="output Markdown; defaults beside asset")
    parser.add_argument("--results-dir", type=Path, default=None, help="render every single/*.json")
    parser.add_argument("--all", action="store_true", help="with --results-dir, render all single assets")
    args = parser.parse_args()

    if args.results_dir:
        results = args.results_dir.resolve()
        assets = asset_files(results)  # 唯一实现：lib.source_registry
        if not assets:
            raise SystemExit(f"no single/*.json or multi/*.json under {results}")
        pairs = [(asset, asset.with_suffix(".md")) for asset in assets]
    elif args.asset:
        asset = args.asset.resolve()
        out = args.out.resolve() if args.out else asset.with_suffix(".md")
        pairs = [(asset, out)]
    else:
        parser.error("provide --asset or --results-dir")

    if not args.all and args.results_dir and len(pairs) > 1:
        parser.error("--results-dir renders all assets; pass --all to confirm")

    for asset_path, out_path in pairs:
        data = json.loads(asset_path.read_text(encoding="utf-8"))
        text = render(data, asset_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8", newline="\n")
        print(f"{asset_path.name} -> {out_path} ({len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
