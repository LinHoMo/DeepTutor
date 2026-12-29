"""一页纸完成度报告：把 JSON 门禁翻译成人能读的结论。

回答三个问题：**这本书读到什么程度、哪里薄弱、下一步该做什么**。
只陈述事实与诊断，不做质量评级——"工程门禁通过"不等于"语义正确"。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from funnelread.projects.personal import PersonalProject


@dataclass
class SourceReport:
    source_id: str
    title: str = ""
    scope: str = ""
    chapters_with_text: int = 0
    disposition: Dict[str, int] = field(default_factory=dict)
    arguments: int = 0
    anchors: int = 0
    confidence: Dict[str, int] = field(default_factory=dict)
    statement_types: Dict[str, int] = field(default_factory=dict)
    citation_precision: Optional[Dict] = None
    extraction_status: str = ""
    evidence_grade: str = "unknown"
    reader_status: str = "not_tested"
    gates: List[Dict] = field(default_factory=list)
    weak_points: List[str] = field(default_factory=list)
    next_steps: List[str] = field(default_factory=list)


def build_report(project: PersonalProject) -> Dict:
    """生成项目级完成度报告。"""
    sources: List[SourceReport] = []
    for source_id in _source_ids(project):
        sources.append(_source_report(project, source_id))
    return {
        "project": project.manifest.title,
        "status": project.manifest.status,
        "scope": project.manifest.scope,
        "sources": [s.__dict__ for s in sources],
        "reading_cost": project.status_report().get("reading_cost", {}),
    }


def _source_ids(project: PersonalProject) -> List[str]:
    ids = [s.get("source_id") for s in project.manifest.sources if s.get("source_id")]
    if ids:
        return sorted(set(ids))
    # 收编项目：从资产反查
    found: List[str] = []
    for pattern in ("asset/*.json", "single/*.json"):
        for path in sorted(project.root.glob(pattern)):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            for sid in (data.get("metadata") or {}).get("source_ids") or []:
                if sid not in found:
                    found.append(sid)
    return sorted(found)


def _source_report(project: PersonalProject, source_id: str) -> SourceReport:
    report = SourceReport(source_id=source_id)
    asset = _load(project.asset_path(source_id))
    if asset:
        meta = asset.get("metadata") or {}
        report.title = meta.get("title", source_id)
        contract = meta.get("reading_contract") or {}
        report.scope = contract.get("scope", "")
        report.reader_status = meta.get("reader_status", "not_tested")
        report.extraction_status = str(meta.get("extraction_status") or "")
        arguments = asset.get("core_arguments") or []
        report.arguments = len(arguments)
        for argument in arguments:
            level = argument.get("confidence", "未知")
            report.confidence[level] = report.confidence.get(level, 0) + 1
            stype = argument.get("statement_type", "未知")
            report.statement_types[stype] = report.statement_types.get(stype, 0) + 1
            report.anchors += len(set(argument.get("source_refs") or []))
        coverage = meta.get("citation_coverage") or {}
        report.chapters_with_text = int(coverage.get("chapters_with_text") or 0)

    # R3 引用精确率：优先读新布局的 quality/，收编项目读 results-dir 的 quality/
    for candidate in (
        project.path("quality", "evidence-relevance.json"),
        project.root / "quality" / "evidence-relevance.json",
    ):
        relevance = _load(candidate)
        if relevance and relevance.get("citation_precision"):
            report.citation_precision = relevance["citation_precision"]
            break

    # 章节处置
    disp_path = project.reading_dir(source_id) / "chapter-disposition.json"
    if not disp_path.exists():
        disp_path = project.extracted_dir(source_id) / "quality" / "chapter-disposition-full.json"
    if not disp_path.exists():
        disp_path = project.extracted_dir(source_id) / "quality" / "chapter-disposition.json"
    disposition = _load(disp_path)
    if disposition:
        for chapter in disposition.get("chapters") or []:
            status = chapter.get("status", "未知")
            report.disposition[status] = report.disposition.get(status, 0) + 1
        if not report.chapters_with_text:
            report.chapters_with_text = len(disposition.get("chapters") or [])

    # 门禁：新布局 gates/<sid>-<profile>.json；收编项目在 quality/checks-summary.json
    if project.gates_dir().exists():
        for gate_path in sorted(project.gates_dir().glob(f"{source_id}-*.json")):
            record = _load(gate_path)
            if record:
                report.gates.append({
                    "profile": record.get("profile"),
                    "ok": record.get("ok"),
                    "failed": [g["name"] for g in record.get("gates", []) if not g.get("ok")],
                })
    summary = _load(project.root / "quality" / "checks-summary.json")
    if summary and not report.gates:
        checks = summary.get("checks") or []
        failed = [c.get("name") or c.get("check") for c in checks if c.get("ok") is False]
        report.gates.append({
            "profile": summary.get("profile"),
            "ok": not failed,
            "failed": [f for f in failed if f],
            "source": "quality/checks-summary.json",
        })

    _diagnose(report)
    return report


def _diagnose(report: SourceReport) -> None:
    """生成薄弱点与下一步（只基于可判定事实）。"""
    total = sum(report.disposition.values())
    if total == 0:
        report.weak_points.append("没有章节处置记录：尚未开始阅读或未生成处置文件")
        report.next_steps.append("运行 run 生成简报与处置，或检查 chapter-disposition 路径")
        return

    unread = report.disposition.get("not_read", 0) + report.disposition.get("inherited_unverified", 0)
    if unread and report.scope == "full":
        report.weak_points.append(f"{unread} 章未读/未验证，与 full 契约冲突")
        report.next_steps.append("补读这些章节，或把 scope 改为 thematic 并说明范围")
    elif unread:
        report.weak_points.append(f"{unread} 章在声明范围之外（thematic 允许，但需透明）")

    cited = report.disposition.get("read_cited", 0)
    if total and cited / total < 0.5:
        report.weak_points.append(
            f"仅 {cited}/{total} 章被论点直接引用（{cited/total:.0%}）——可能是短章结集，"
            "也可能读得不够深；需回原文判断"
        )

    if report.arguments == 0:
        report.weak_points.append("没有核心论点：资产为空或装配失败")
        report.next_steps.append("检查 merge 是否产出候选论点")
    else:
        low = report.confidence.get("低", 0)
        if low / report.arguments > 0.5:
            report.weak_points.append(
                f"{low}/{report.arguments} 条论点置信度为低（单一锚点或无跨章佐证）"
            )
            report.next_steps.append("为低置信论点补第二处独立锚点，或降级其表述强度")

        original = report.statement_types.get("原文主张", 0)
        derived = report.statement_types.get("综合归纳", 0) + report.statement_types.get("解读", 0)
        if derived and derived / report.arguments > 0.6:
            report.weak_points.append(
                f"{derived}/{report.arguments} 条是综合归纳或解读——注意区分作者原话与你的归纳"
            )

    precision = report.citation_precision
    if precision and precision.get("total_anchors") and precision["precision"] < 0.8:
        samples = ", ".join(str(item.get("ref")) for item in (precision.get("unrelated") or [])[:3])
        report.weak_points.append(
            f"引用精确率 {precision['precision']:.0%}：{precision['total_anchors'] - precision['supporting_anchors']}"
            f" 个锚点与所挂论点的相关性低于阈值（Exclusivity）——{'；'.join(filter(None, [samples])) or '明细见 evidence-relevance.json'}"
        )
        report.next_steps.append("复核无关锚点：删除夹带的段引用，或把论点拆到真正支持的锚点上")

    failed = [g for g in report.gates if not g.get("ok")]
    if failed:
        names = ", ".join(f"{g['profile']}:{','.join(g['failed'])}" for g in failed)
        report.weak_points.append(f"门禁未通过：{names}")
        report.next_steps.append("按失败项修复后重跑 gate")
    elif report.gates:
        report.next_steps.append("门禁通过；若要对外发布，确认证据等级与读者状态声明")
    else:
        report.next_steps.append("尚未跑门禁：运行 gate --profile standard")

    if report.reader_status == "not_tested":
        report.weak_points.append("未经读者验证（reader_status=not_tested）")

    # R7：来源完整性必须进薄弱点。unknown 是最容易被"门禁全绿"掩盖的一条——
    # 它不阻断任何检查，却决定了所有结论能不能外推到原始来源。
    if report.extraction_status == "unknown":
        report.weak_points.append(
            "来源完整性未确认（extraction_status=unknown）：提取已完成，但不能断言拿到了原始全文；"
            "门禁通过不改变这一点。"
        )
        report.next_steps.append("确认提取覆盖（对照原书页数/目录），或在报告中明确标注来源不完整")
    elif report.extraction_status == "partial":
        report.weak_points.append("来源不完整（extraction_status=partial）：已登记具体缺口，未读部分不冒充读过。")
    elif report.extraction_status == "insufficient":
        report.weak_points.append("内容不足（extraction_status=insufficient）：正文过短或为空，不足以支撑精读。")


def _source_label(status: str) -> str:
    """来源状态的人话标签（与 render_report._source_sentence 同口径）。"""
    return {
        "complete": "完整（与本地纯文本逐字节一致）",
        "partial": "不完整（已登记缺口）",
        "unknown": "完整性未确认（提取已完成，不能断言拿到原始全文）",
        "insufficient": "内容不足",
    }.get(status, status)


def render_text(report: Dict) -> str:
    """渲染成终端可读的一页纸。"""
    lines = [f"# {report['project']}  ·  完成度报告", ""]
    cost = report.get("reading_cost") or {}
    if cost.get("chapters_read"):
        lines.append(
            f"阅读代价：{cost['chapters_read']} 章、{cost['claims']} 条 claim、"
            f"输入 {cost.get('input_chars', 0):,} 字符"
        )
        lines.append("")
    for source in report["sources"]:
        lines.append(f"## {source['source_id']}  {source.get('title', '')}")
        lines.append(f"范围：{source.get('scope') or '未声明'}  ·  "
                     f"论点 {source['arguments']} 条  ·  锚点 {source['anchors']} 个  ·  "
                     f"读者状态 {source['reader_status']}")
        source_status = source.get("extraction_status") or ""
        if source_status:
            lines.append(f"来源：{_source_label(source_status)}")
        if source["disposition"]:
            parts = "，".join(f"{k} {v}" for k, v in sorted(source["disposition"].items()))
            lines.append(f"章节处置：{parts}")
        if source["confidence"]:
            parts = "，".join(f"{k} {v}" for k, v in sorted(source["confidence"].items()))
            lines.append(f"置信度：{parts}")
        if source["statement_types"]:
            parts = "，".join(f"{k} {v}" for k, v in sorted(source["statement_types"].items()))
            lines.append(f"论点性质：{parts}")
        precision = source.get("citation_precision")
        if precision and precision.get("total_anchors"):
            lines.append(
                f"引用精确率：{precision['precision']:.0%}"
                f"（支持性锚点 {precision['supporting_anchors']}/{precision['total_anchors']}）"
            )
        if source["weak_points"]:
            lines.append("")
            lines.append("**薄弱点**")
            for point in source["weak_points"]:
                lines.append(f"- {point}")
        if source["next_steps"]:
            lines.append("")
            lines.append("**下一步**")
            for step in source["next_steps"]:
                lines.append(f"- {step}")
        lines.append("")
    return "\n".join(lines)


def _load(path: Path) -> Optional[Dict]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def write_vault_overview(project: PersonalProject, out_path: Optional[Path] = None) -> Path:
    """把完成度报告投影到 vault 的 ``00 总览``，手机上能看到同一份结论。"""
    report = build_report(project)
    text = render_text(report)
    target = Path(out_path) if out_path else project.mine_dir().parent / "00 完成度总览.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    frontmatter = (
        "---\n"
        "funnelread_projection: completion\n"
        f"project: {json.dumps(report['project'], ensure_ascii=False)}\n"
        f"generated_from: {json.dumps('reading/ + asset/ + quality/', ensure_ascii=False)}\n"
        "tags: [funnelread/report]\n"
        "---\n\n"
    )
    target.write_text(frontmatter + text, encoding="utf-8")
    return target
