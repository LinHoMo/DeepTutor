"""lint 预检：提交前自查资产，不联网、不跑全套门禁。

借鉴 [DeepCitation](https://github.com/DeepCitation/deepcitation) 的 lint 思路：
在昂贵的验证之前，先用零成本的语法检查拦下最常见的低级错误——
引用格式、锚点拼写、空字段、重复 ID。

定位：``gate`` 是判定（过/不过），``lint`` 是自查（找出可修复的错误并给出修法）。
lint 通过不代表门禁会过；lint 不过则门禁一定不过。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from funnelread.core.ident import PARA_REF, PAGE_REF, SECTION_REF

# 常见拼写错误的自动修法
COMMON_FIXES = {
    "#c": "#C",    # 小写章号
    "#p.": "#p.",  # 页引用保持
    "：": ":",     # 中文冒号
    "－": "-",     # 全角连字符
    "—": "-",      # 破折号
}
_ANCHOR_RE = re.compile(r"S\d{3}#[A-Za-z0-9\.\-：：—－]+")


@dataclass
class LintIssue:
    kind: str        # error | warning
    where: str       # 位置（JSON path 风格）
    message: str
    fix: str = ""    # 自动修法（如可修）

    def to_dict(self) -> Dict:
        return {"kind": self.kind, "where": self.where,
                "message": self.message, **({"fix": self.fix} if self.fix else {})}


@dataclass
class LintReport:
    issues: List[LintIssue] = field(default_factory=list)
    asset_path: str = ""
    stats: Dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not any(i.kind == "error" for i in self.issues)

    def errors(self) -> List[LintIssue]:
        return [i for i in self.issues if i.kind == "error"]

    def warnings(self) -> List[LintIssue]:
        return [i for i in self.issues if i.kind == "warning"]

    def to_dict(self) -> Dict:
        return {
            "ok": self.ok,
            "asset": self.asset_path,
            "stats": self.stats,
            "errors": [i.to_dict() for i in self.errors()],
            "warnings": [i.to_dict() for i in self.warnings()],
        }


def lint_asset(asset: Dict, *, anchors: Optional[set] = None) -> LintReport:
    """对资产做零成本语法检查。``anchors`` 是合法锚点集合（可选，用于存在性预检）。"""
    report = LintReport()
    meta = asset.get("metadata") or {}
    report.stats["arguments"] = len(asset.get("core_arguments") or [])
    report.stats["mode"] = asset.get("mode", "?")

    seen_ids: set = set()
    for index, argument in enumerate(asset.get("core_arguments") or []):
        path = f"core_arguments[{index}]"
        aid = argument.get("argument_id", "")
        if not aid:
            report.issues.append(LintIssue("error", path, "缺 argument_id"))
        elif aid in seen_ids:
            report.issues.append(LintIssue("error", path, f"argument_id 重复: {aid}"))
        else:
            seen_ids.add(aid)

        if not str(argument.get("argument", "")).strip():
            report.issues.append(LintIssue("error", path, "argument 为空",
                                           fix="补一句可追溯到原文的主张"))

        refs = argument.get("source_refs") or []
        if not refs:
            report.issues.append(LintIssue("error", path, "source_refs 为空"))
        for position, ref in enumerate(refs):
            issue = _check_ref(ref, f"{path}.source_refs[{position}]", anchors)
            if issue:
                report.issues.append(issue)

        for ev_index, evidence in enumerate(argument.get("evidence") or []):
            ev_path = f"{path}.evidence[{ev_index}]"
            if not str(evidence.get("claim", "")).strip():
                report.issues.append(LintIssue("error", ev_path, "evidence.claim 为空"))
            if re.search(r"!\[[^\]]*\]\([^)]*\)", str(evidence.get("claim", ""))):
                report.issues.append(LintIssue(
                    "warning", f"{ev_path}.claim",
                    "证据含图片引用标记（可能是 OCR 粘贴残留）",
                    fix="对照原文替换为实际字符（如 ¼/¾）"))
            for position, ref in enumerate(evidence.get("source_refs") or []):
                issue = _check_ref(ref, f"{ev_path}.source_refs[{position}]", anchors)
                if issue:
                    report.issues.append(issue)

        # 归纳/解读必须有 basis_refs
        if argument.get("statement_type") in ("综合归纳", "解读"):
            basis = argument.get("basis_refs") or []
            if not basis:
                report.issues.append(LintIssue(
                    "error", path,
                    f"statement_type={argument.get('statement_type')} 缺 basis_refs",
                    fix="补上归纳所依据的原文锚点"))

        # 图片残留（真实数据踩过的坑：分数符号被替换成图片链接）
        # 同时扫论点正文与证据 claim——S001 的残留就藏在 evidence 里
        for key, where in (("argument", f"{path}.argument"),
                           ("argument", path)):
            text = str(argument.get(key, ""))
            if re.search(r"!\[[^\]]*\]\([^)]*\)", text):
                report.issues.append(LintIssue(
                    "warning", where,
                    "正文含图片引用标记（可能是 OCR 粘贴残留）",
                    fix="对照原文替换为实际字符（如 ¼/¾）"))
                break

    # metadata 基本项
    if not (meta.get("source_ids") or []):
        report.issues.append(LintIssue("error", "metadata.source_ids", "为空"))
    return report


def _check_ref(ref: str, where: str, anchors: Optional[set]) -> Optional[LintIssue]:
    """单条引用的语法与（可选）存在性检查。"""
    ref = str(ref).strip()
    if PARA_REF.match(ref) or PAGE_REF.match(ref) or SECTION_REF.match(ref):
        if anchors is not None and ref not in anchors:
            return LintIssue("warning", where, f"锚点语法正确但提取层里不存在: {ref}",
                             fix="核对章节号/段号是否拼写正确")
        return None
    # 语法不对：尝试给出修法
    fixed = ref
    for bad, good in COMMON_FIXES.items():
        if bad in fixed:
            fixed = fixed.replace(bad, good)
    fixed_m = re.sub(r"S(\d{3})#([a-z])", lambda m: f"S{m.group(1)}#{m.group(2).upper()}", fixed)
    if fixed_m != ref and (PARA_REF.match(fixed_m) or PAGE_REF.match(fixed_m)):
        return LintIssue("error", where, f"引用语法错误: {ref}",
                         fix=f"疑似应为 {fixed_m}")
    return LintIssue("error", where, f"引用语法错误: {ref}",
                     fix="格式应为 Sxxx#Cxxx-Pxxxx、Sxxx#p.N 或 Sxxx#section:标题")


def lint_file(path: str | Path, *, anchors: Optional[set] = None) -> LintReport:
    asset = json.loads(Path(path).read_text(encoding="utf-8"))
    report = lint_asset(asset, anchors=anchors)
    report.asset_path = str(path)
    return report
