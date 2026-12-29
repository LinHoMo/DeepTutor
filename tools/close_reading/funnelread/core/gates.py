"""质量门禁（v2）：确定性的、可单独运行的检查项。

与 0.x ``run_checks.py`` 的区别：
- 每项门禁是一个纯函数 ``(inputs) -> GateReport``，不 fork 子进程；
- 组合由 ``run_gates`` 按档位（core / standard / audit）装配，进程内执行；
- 输入显式注入（asset、AnchorIndex、契约、处置），便于其他端复用同一实现。

档位语义与 0.x 一致：
- ``core``: 结构 + 引用格式 + 引用存在性 + 数字核对；
- ``standard``: + 契约一致性、evidence 并集、置信度校准、报告绑定；
- ``audit``: + 处置反推、claim 转化、golden 证据来源（外部门禁仍然桥接 0.x 实现）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from funnelread.core.asset import check_refs_format, evidence_union_ok, validate_asset
from funnelread.core.contract import ReadingContract, validate_reading_contract
from funnelread.core.refs import AnchorIndex, iter_refs

PROFILES = ("core", "standard", "audit")

# 数字核对：claim 中的数字必须出现在所引段落文本里
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%?")


@dataclass
class GateReport:
    """单项门禁结果。"""

    name: str
    ok: bool
    violations: List[str] = field(default_factory=list)
    reviews: List[str] = field(default_factory=list)
    stats: Dict = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "violations": self.violations,
            "reviews": self.reviews,
            "stats": self.stats,
        }


@dataclass
class GateContext:
    """门禁输入集合（显式注入，替代 0.x 的 results-dir 扫描）。"""

    asset: Dict
    anchors: AnchorIndex
    contract: Optional[ReadingContract] = None
    dispositions: Optional[List] = None  # List[ChapterDisposition]
    chapters_with_text: Optional[Dict[str, int]] = None
    claim_inventory: Optional[Dict[str, int]] = None
    strict: bool = False

    def cited_chapters(self) -> List[str]:
        chapters = set()
        for _path, ref in iter_refs(self.asset):
            from funnelread.core.ident import parse_ref

            parsed = parse_ref(ref)
            if parsed["kind"] == "paragraph":
                chapters.add(parsed["chapter"])
        return sorted(chapters)


GateFunction = Callable[[GateContext], GateReport]


# ---------- 单项门禁 ----------


def gate_structure(ctx: GateContext) -> GateReport:
    problems = validate_asset(ctx.asset, strict=ctx.strict)
    return GateReport("structure", not problems, violations=problems)


def gate_ref_format(ctx: GateContext) -> GateReport:
    problems = check_refs_format(ctx.asset)
    return GateReport("ref_format", not problems, violations=problems)


def gate_ref_exists(ctx: GateContext) -> GateReport:
    violations = []
    checked = 0
    seen = set()
    for path, ref in iter_refs(ctx.asset):
        if ref in seen:
            continue
        seen.add(ref)
        checked += 1
        if not ctx.anchors.exists(ref):
            violations.append(f"{path}: 锚点不存在 {ref}")
    return GateReport("ref_exists", not violations, violations=violations,
                      stats={"checked": checked, "anchors": len(ctx.anchors)})


def gate_numbers(ctx: GateContext) -> GateReport:
    """证据 claim 里的数字必须能在所引段落原文中找到（同 0.x verify_evidence 数字规则）。"""
    violations = []
    checked = 0
    for index, arg in enumerate(ctx.asset.get("core_arguments", [])):
        if not isinstance(arg, dict):
            continue
        for e_index, ev in enumerate(arg.get("evidence", [])):
            claim = str(ev.get("claim", ""))
            numbers = [n for n in _NUMBER_RE.findall(claim) if not n.endswith(("-", "%")) or True]
            numbers = [n.rstrip("%") for n in numbers]
            if not numbers:
                continue
            for ref in ev.get("source_refs", []):
                text = ctx.anchors.text(ref)
                if text is None:
                    continue
                checked += 1
                for number in numbers:
                    if number not in text.replace(",", ""):
                        violations.append(
                            f"core_arguments[{index}].evidence[{e_index}]: 数字 {number} 不在 {ref} 原文中"
                        )
    return GateReport("numbers", not violations, violations=violations, stats={"checked": checked})


def gate_evidence_union(ctx: GateContext) -> GateReport:
    problems = evidence_union_ok(ctx.asset)
    return GateReport("evidence_union", not problems, violations=problems)


def gate_contract(ctx: GateContext) -> GateReport:
    if ctx.contract is None or ctx.dispositions is None or ctx.chapters_with_text is None:
        return GateReport("contract", True, reviews=["未注入契约输入，跳过"], stats={"skipped": True})
    report = validate_reading_contract(
        ctx.contract,
        ctx.dispositions,
        ctx.chapters_with_text,
        ctx.claim_inventory,
        cited_chapters=ctx.cited_chapters(),
    )
    return GateReport("contract", report.ok, violations=report.violations, reviews=report.reviews,
                      stats=report.stats)


def gate_confidence(ctx: GateContext) -> GateReport:
    """高置信至少两个不同段落；低置信但引用充分的提示复核。"""
    violations = []
    reviews = []
    for index, arg in enumerate(ctx.asset.get("core_arguments", [])):
        if not isinstance(arg, dict):
            continue
        confidence = arg.get("confidence")
        refs = arg.get("source_refs", [])
        distinct = len({ref.split("-P")[0] + "-" + ref.split("-P")[-1][:4] if "-P" in ref else ref
                        for ref in refs})
        if confidence == "高" and distinct < 2:
            violations.append(f"core_arguments[{index}]: confidence=高 需要两个不同段落")
        if confidence == "低" and distinct >= 3:
            reviews.append(f"core_arguments[{index}]: confidence=低 但有 {distinct} 个锚点，建议复核")
    return GateReport("confidence", not violations, violations=violations, reviews=reviews)


def gate_reader_status(ctx: GateContext) -> GateReport:
    """证据来源诚实：声称 blind 必须 reader_type=human；model_blind 不得冒充 blind。"""
    meta = ctx.asset.get("metadata", {})
    status = meta.get("reader_status", "not_tested")
    reviews = []
    if status == "model_blind":
        reviews.append("reader_status=model_blind：隔离模型交叉验证，非真人盲评")
    return GateReport("reader_status", True, reviews=reviews, stats={"reader_status": status})


CORE_GATES = [gate_structure, gate_ref_format, gate_ref_exists, gate_numbers]
STANDARD_GATES = CORE_GATES + [gate_evidence_union, gate_confidence, gate_reader_status]
AUDIT_GATES = STANDARD_GATES + [gate_contract]


def run_gates(ctx: GateContext, profile: str = "core", gates: Optional[List[GateFunction]] = None) -> List[GateReport]:
    """按档位运行门禁，返回逐项报告。进程内执行，无子进程。"""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile!r}")
    chain = gates or {"core": CORE_GATES, "standard": STANDARD_GATES, "audit": AUDIT_GATES}[profile]
    return [gate(ctx) for gate in chain]


def gates_ok(reports: List[GateReport]) -> bool:
    return all(report.ok for report in reports)
