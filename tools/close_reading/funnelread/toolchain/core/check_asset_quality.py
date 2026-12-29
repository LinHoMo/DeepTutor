#!/usr/bin/env python3
"""0.11.0 资产质量检查：引用并集、置信度校准、论点范围、语义覆盖、论点/主题去重。

这些检查回答的是 0.10.x 原有门禁答不出的问题：
- 顶层 `source_refs` 是否漏掉了 evidence 里的锚点（引用存在≠引用完整）；
- 标“高”的论点是否真有两个不同章节的直接段落；
- 论点里出现、但所引原文没有的关键限定词/绝对化词/数字（范围越界）；
- 论点实际引用了多少有正文的章节（不是父块加载覆盖率）；
- 同一主题内是否有语义重复的论点、是否有单论点主题/超载主题。

默认退出码只对硬问题失败（引用并集、full 模式语义覆盖、明确过度自信、资产解析失败）；
范围词、去重、主题、预算属于 review warning，写进报告供人确认。传
`--strict` 把这些 warning 也升级为失败（过度自信本来就是 critical，不需要开关）；
`--strict-scope` 只把未解释的范围词升级。
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import (  # noqa: E402
    argument_refs,
    asset_files,
    build_metrics,
    iter_arguments,
    iter_documents,
    load_json,
    refs_chapters,
)
from lib.source_registry import source_content_paths  # noqa: E402

# 改变结论适用范围的词。不是"错词表"，而是必须回原文确认的标记。
# 领域启发式（换书需复核）：开头两个"余钱/量力"来自投资类图书的资金限定语，
# 换到别的领域可能不再是关键限定；其余为通用绝对化/保证词。改词表只影响
# warning 级范围提示，不改变硬门禁结论。
SCOPE_TERMS = (
    "余钱",
    "量力",
    "永远",
    "从不",
    "唯一",
    "必然",
    "所有",
    "任何",
    "完全",
    "彻底",
    "必须",
    "一定",
    "保证",
    "无风险",
    "稳赚",
    "稳赢",
    "只涨",
    "只赚",
    "零风险",
    "绝对",
    "只能",
    "绝无",
    "无一",
)
QUOTE_RE = re.compile(r"[“「]([^”」]{2,40})[”」]|\"([^\"]{2,40})\"")
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?(?:%|％|倍|年|月|日|元|点)?)")


def normalize(text: str) -> str:
    return re.sub(r"[\s\-—_，,。；;：:（）()、]+", "", text)


SECTION_NOISE_RE = re.compile(r"[\s\-—_，,。；;：:（）()、\"'“”‘’$￥]+")


def normalize_section(text: str) -> str:
    raw = str(text or "")
    cleaned = SECTION_NOISE_RE.sub("", raw)
    # 只剥“1. 大机构”这类列表编号；不碰“3000 点”这种以数字开头的标题。
    if re.match(r"^[0-9]+[.、)）]\s*", raw):
        cleaned = re.sub(r"^[0-9]+", "", cleaned)
    return cleaned.lower()


def near_duplicate(left: str, right: str) -> bool:
    """相邻标题是不是同一条的两次写法（OCR 修正/编号重复）。

    纯序号差异（规律二 vs 规律三）不算重复；只差一个非数字字符的
    近同标题才算，例如“认镑/认错”“前 $ 名/前几名”。
    """
    a, b = normalize_section(left), normalize_section(right)
    if not a or not b or min(len(a), len(b)) < 6:
        return False
    if a == b:
        return True
    matcher = difflib.SequenceMatcher(None, a, b)
    if matcher.ratio() < 0.9:
        return False
    diffs = "".join(a[i1:i2] + b[j1:j2] for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal")
    return bool(diffs) and not all(ch in "一二三四五六七八九十0123456789" for ch in diffs)


def load_source_texts(results_dir: Path) -> Dict[str, Dict[str, str]]:
    """source_id -> {paragraph_ref: text}，用于范围词回查。"""
    from core.verify_evidence import load_paragraphs

    mapping: Dict[str, Dict[str, str]] = {}
    for source_id, content in source_content_paths(results_dir).items():
        paragraphs, _ = load_paragraphs(content)
        mapping[str(source_id)] = paragraphs
    return mapping


def source_text_for_refs(refs: Iterable[str], sources: Dict[str, Dict[str, str]]) -> str:
    parts: List[str] = []
    for ref in refs:
        for source_id, paragraphs in sources.items():
            if not ref.startswith(source_id):
                continue
            text = paragraphs.get(ref)
            if text:
                parts.append(text)
                break
    return "\n".join(parts)


def scope_terms(argument: str) -> List[str]:
    terms: List[str] = []
    for term in SCOPE_TERMS:
        if term in argument and term not in terms:
            terms.append(term)
    for match in QUOTE_RE.finditer(argument):
        phrase = match.group(1) or match.group(2) or ""
        phrase = phrase.strip()
        if phrase and phrase not in terms:
            terms.append(phrase)
    for match in NUMBER_RE.finditer(argument):
        number = match.group(1)
        if number and number not in terms:
            terms.append(number)
    return terms


def scope_exemptions(document: Dict[str, Any]) -> Dict[str, Set[str]]:
    result: Dict[str, Set[str]] = {}
    for item in (document.get("metadata") or {}).get("scope_exceptions") or []:
        if not isinstance(item, dict):
            continue
        argument_id = str(item.get("argument_id") or "")
        terms = item.get("terms") or []
        if argument_id and isinstance(terms, list):
            result.setdefault(argument_id, set()).update(str(term) for term in terms)
    return result


def check_asset(path: Path, results_dir: Path, sources: Dict[str, Dict[str, str]]) -> Dict[str, Any]:
    asset = load_json(path)
    schema_version = str(asset.get("schema_version") or "")
    metrics = build_metrics(asset, results_dir)
    counts = metrics["metrics"]
    issues: List[Dict[str, Any]] = []

    if not metrics["ref_union"]["pass"]:
        issues.append(
            {
                "kind": "ref_union",
                "severity": "critical",
                "detail": f"顶层 source_refs 漏掉 {len(metrics['ref_union']['missing_from_top'])} 个 evidence 锚点",
                "missing": metrics["ref_union"]["missing_from_top"][:20],
            }
        )

    coverage = metrics["citation_coverage"]

    # R7：在来源不完整的资产上声称真人盲评，结论不可外推到原书——判 critical。
    # model_blind（隔离模型）不是真人背书，只提示不阻断。
    meta = asset.get("metadata") or {}
    extraction_status = str(meta.get("extraction_status") or "")
    reader_status = str(meta.get("reader_status") or "")
    if reader_status == "blind" and extraction_status in ("unknown", "partial", "insufficient"):
        issues.append(
            {
                "kind": "blind_on_incomplete_source",
                "severity": "critical",
                "detail": (
                    f"reader_status=blind（声称真人盲评）但 extraction_status={extraction_status}："
                    "来源不完整时的盲评结论只能证明'这份资产读得懂'，不能证明'原书如此'。"
                    "补全来源，或把 reader_status 降级并说明。"
                ),
            }
        )
    elif reader_status == "model_blind" and extraction_status == "unknown":
        issues.append(
            {
                "kind": "model_blind_on_unknown_source",
                "severity": "info",
                "detail": "隔离交叉验证建立在完整性未确认的来源上：结论限定于'这份资产内部自洽'。",
            }
        )
    if coverage["coverage_mode"] == "full" and coverage["cited_ratio"] < 0.8:
        issues.append(
            {
                "kind": "citation_sparse",
                "severity": "warning",
                "detail": (
                    f"full 模式已声明全章处置，但只有 {coverage['chapters_cited']}/"
                    f"{coverage['chapters_with_text']} 个有正文章节被论点直接引用；引用率只作诊断"
                ),
            }
        )
    elif coverage["coverage_mode"] == "thematic" and coverage["chapters_cited"] < coverage["chapters_with_text"]:
        issues.append(
            {
                "kind": "citation_coverage",
                "severity": "warning",
                "detail": f"thematic 模式引用 {coverage['chapters_cited']}/{coverage['chapters_with_text']}，范围外章节见阅读契约",
            }
        )

    if counts["arguments"] > counts["argument_budget_approved_limit"]:
        issues.append(
            {
                "kind": "argument_budget",
                "severity": "warning",
                "detail": f"{counts['arguments']} 条论点超过已批准上限 {counts['argument_budget_approved_limit']}",
            }
        )
    elif counts["arguments"] > 16:
        issues.append(
            {
                "kind": "argument_budget",
                "severity": "info",
                "detail": f"{counts['arguments']} 条论点超过默认 16 条上限；已声明 argument_budget_exception",
            }
        )

    # 论点性质：1.3 必须显式声明；综合归纳/解读必须带 basis_refs。
    # 置信度：高必须有两个不同章节的直接段落；同章多段只能中。
    for argument in iter_arguments(asset):
        statement_type = argument.get("statement_type")
        if schema_version == "1.3" and statement_type not in {"原文主张", "综合归纳", "解读"}:
            issues.append(
                {
                    "kind": "statement_type",
                    "severity": "critical",
                    "argument_id": argument.get("argument_id"),
                    "detail": "schema 1.3 论点必须声明 statement_type=原文主张/综合归纳/解读",
                }
            )
        if statement_type in {"综合归纳", "解读"}:
            basis_refs = argument.get("basis_refs") or []
            if not basis_refs:
                issues.append(
                    {
                        "kind": "statement_basis",
                        "severity": "critical" if schema_version == "1.3" else "info",
                        "argument_id": argument.get("argument_id"),
                        "detail": f"statement_type={statement_type} 但没有 basis_refs",
                    }
                )
        chapters = refs_chapters(argument_refs(argument))
        candidate = "高" if len(chapters) >= 2 else ("中" if argument_refs(argument) else "低")
        current = argument.get("confidence")
        if current == "高" and candidate != "高":
            issues.append(
                {
                    "kind": "confidence_overgraded",
                    "severity": "critical",
                    "argument_id": argument.get("argument_id"),
                    "detail": f"标为高，但只覆盖 {len(chapters)} 个章节（候选 {candidate}）",
                }
            )
        elif current in ("中", "低") and candidate == "高" and statement_type in (None, "原文主张"):
            issues.append(
                {
                    "kind": "confidence_review",
                    "severity": "info",
                    "argument_id": argument.get("argument_id"),
                    "detail": f"标为{current}，但覆盖 {len(chapters)} 个章节；可人工确认是否升为高，不自动升级",
                }
            )
        basis = str(argument.get("confidence_basis") or "")
        if current == "高" and basis and not re.search(r"章|不同|两个|两段|多段", basis):
            issues.append(
                {
                    "kind": "confidence_basis",
                    "severity": "warning",
                    "argument_id": argument.get("argument_id"),
                    "detail": "置信度依据没有说明“不同章节/两个段落”，需要补依据",
                }
            )

        # section_path 只校验“非空”会放过两种坏数据：同一标题被追加成两层，
        # 以及 OCR 修正版与原文版并存。两者都会让引用定位指向错误层级。
        section_path = argument.get("section_path") or []
        argument_id = argument.get("argument_id")
        if schema_version == "1.3" and not section_path:
            issues.append(
                {
                    "kind": "section_path_missing",
                    "severity": "critical",
                    "argument_id": argument_id,
                    "detail": "schema 1.3 论点必须带非空 section_path",
                }
            )
        for level in section_path:
            if not str(level).strip():
                issues.append(
                    {
                        "kind": "section_path_empty_level",
                        "severity": "critical",
                        "argument_id": argument_id,
                        "detail": f"section_path 含空层级：{section_path}",
                    }
                )
        for index in range(len(section_path) - 1):
            if near_duplicate(section_path[index], section_path[index + 1]):
                issues.append(
                    {
                        "kind": "section_path_duplicate",
                        "severity": "critical",
                        "argument_id": argument_id,
                        "detail": f"相邻层级重复：{section_path[index]} > {section_path[index + 1]}",
                    }
                )

    # 范围词：论点里出现、所引原文没有，且没有在 metadata.scope_exceptions 里解释。
    for document in iter_documents(asset):
        exemptions = scope_exemptions(document)
        for argument in document.get("core_arguments", []):
            argument_id = str(argument.get("argument_id") or "")
            if argument.get("statement_type") in {"综合归纳", "解读"}:
                # 综合/解读不要求逐词出自同一段原文；它们的依据由 basis_refs 承担。
                continue
            source = source_text_for_refs(argument_refs(argument), sources)
            if not source:
                continue
            missing = []
            for term in scope_terms(str(argument.get("argument") or "")):
                if term in exemptions.get(argument_id, set()):
                    continue
                if normalize(term) and normalize(term) not in normalize(source):
                    missing.append(term)
            if missing:
                issues.append(
                    {
                        "kind": "claim_scope",
                        "severity": "warning",
                        "argument_id": argument_id,
                        "detail": "论点词在所引原文中未找到：" + "、".join(missing[:8]),
                        "terms": missing,
                    }
                )

    # 去重：同主题 Jaccard ≥0.12 进 review；全库最大 ≥0.25 硬警告。
    theme_map = metrics["themes"]["argument_to_theme"]
    pairs = metrics["similarity_pairs"]
    for pair in pairs:
        same_theme = theme_map.get(pair["left"]) and theme_map.get(pair["left"]) == theme_map.get(pair["right"])
        if pair["similarity"] >= 0.12 and same_theme:
            issues.append(
                {
                    "kind": "duplicate_same_theme",
                    "severity": "warning",
                    "detail": f"{pair['left']} / {pair['right']} 相似度 {pair['similarity']}，同主题",
                }
            )
        elif pair["similarity"] >= 0.25:
            issues.append(
                {
                    "kind": "duplicate_global",
                    "severity": "warning",
                    "detail": f"{pair['left']} / {pair['right']} 相似度 {pair['similarity']}，超过全库阈值",
                }
            )

    for theme in metrics["themes"]["singleton_themes"]:
        issues.append({"kind": "singleton_theme", "severity": "warning", "detail": f"单论点主题：{theme}"})
    for theme in metrics["themes"]["oversized_themes"]:
        issues.append({"kind": "oversized_theme", "severity": "warning", "detail": f"主题超过 5 条论点：{theme}"})

    result = {
        "file": str(path),
        "mode": asset.get("mode", "single"),
        "schema_version": schema_version,
        "metrics": counts,
        "citation_coverage": coverage,
        "semantic_coverage": coverage,
        "ref_union": metrics["ref_union"],
        "issues": issues,
        "issue_counts": {},
    }
    for issue in issues:
        result["issue_counts"][issue["kind"]] = result["issue_counts"].get(issue["kind"], 0) + 1
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="把 warning 级问题（去重/主题/置信度依据/引用稀疏）也升级为失败；过度自信本来就是 critical",
    )
    parser.add_argument("--strict-scope", action="store_true", help="把未解释的范围词也当作失败")
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    if not results_dir.is_dir():
        raise SystemExit(f"结果目录不存在：{results_dir}")
    sources = load_source_texts(results_dir)
    assets = []
    for path in asset_files(results_dir):
        try:
            assets.append(check_asset(path, results_dir, sources))
        except (OSError, ValueError, KeyError) as exc:
            # 与 check_reading_contract.py 同口径：解析失败不是"不适用"，
            # 必须计 critical 并阻断，否则损坏资产会以退出码 0 悄悄通过。
            detail = f"{type(exc).__name__}: {exc}"
            assets.append(
                {
                    "file": str(path),
                    "error": detail,
                    "issues": [
                        {"kind": "asset_parse_failed", "severity": "critical", "detail": detail}
                    ],
                }
            )

    critical = [
        issue
        for asset in assets
        for issue in asset.get("issues", [])
        if issue.get("severity") == "critical"
    ]
    strict_scope = [
        issue
        for asset in assets
        for issue in asset.get("issues", [])
        if issue.get("kind") == "claim_scope"
    ]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "assets": assets,
        "summary": {
            "assets": len(assets),
            "critical": len(critical),
            "warnings": sum(1 for asset in assets for issue in asset.get("issues", []) if issue.get("severity") == "warning"),
            "claim_scope": len(strict_scope),
            "errors": sum(1 for asset in assets if asset.get("error")),
        },
    }
    output = args.output or results_dir / "quality" / "asset-quality.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        f"asset-quality: assets={report['summary']['assets']} critical={report['summary']['critical']} "
        f"warnings={report['summary']['warnings']} claim_scope={report['summary']['claim_scope']} -> {output}"
    )
    for asset in assets:
        for issue in asset.get("issues", []):
            if issue.get("severity") == "critical":
                print(f"FAILED {asset.get('file')}: {issue.get('detail')}")
    failed = bool(critical)
    if args.strict and report["summary"]["warnings"]:
        failed = True
    if args.strict_scope and strict_scope:
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
