#!/usr/bin/env python3
"""投影泄漏检测：资产的人读字段不得出现内部字段名。

投影（report-v1 / vault / pack）由资产 JSON 生成；JSON 人读字段干净，投影就干净。
借鉴 paper-reading-workflow-zh 的"后端词漏进正文"检查：证据工作区的内部术语
出现在正式笔记即失败。这里把同一纪律落在资产层——`argument` / `claim` /
`definition` 等给人看的文本里出现 `source_refs` / `schema_version` 这类内部
字段名，意味着提示词或人工编辑把 schema 术语当成了正文内容，投影会把它们
原样展示给读者。

只检查"给人读的字符串字段"；技术层（revision notes、trace、ingestion 记录等）
合法提及字段名，明确豁免。判定只做子串匹配（确定性，无模型），命中即 critical：
这类文本几乎不可能是作者原意，宁可人工复查也不静默放过。

R3 来源：COMPETITIVE-R2.md §四 4.1「投影泄漏检测」（来源 paper-reading-workflow-zh）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import asset_files  # noqa: E402

# 出现在人读文本里即视为泄漏的内部字段名。取的是"读者不应该在正文里看到"的
# schema/管线词汇；锚点语法（Sxxx#Cxxx-Pxxxx）不在列——引用展示是合法内容。
INTERNAL_TOKENS: Tuple[str, ...] = (
    "source_refs",
    "basis_refs",
    "counter_evidence",
    "statement_type",
    "confidence_basis",
    "citation_coverage",
    "reading_contract",
    "reader_status",
    "asset_sha256",
    "section_path",
    "schema_version",
    "evidence_type",
    "chapter_disposition",
    "target_chapters",
    "extraction_status",
)

# 人读字符串字段的 key 白名单：只查这些 key 下的字符串（含嵌套）。
HUMAN_STRING_KEYS = frozenset({
    "argument", "claim", "definition", "term", "action", "issue", "reason",
    "note", "summary", "title",
})

# display.key_points 是列表字段，key 本身不在白名单里，单独展开。
LIST_STRING_KEYS = frozenset({"key_points", "prerequisites"})

# 技术层豁免：这些 key 下允许出现内部字段名（变更说明/审计记录合法引用 schema 词）。
EXEMPT_KEYS = frozenset({
    "revision_notes", "change_summary", "trace", "audit", "provenance",
    "extraction_budget_note", "argument_budget_exception", "limits",
    "scope_exceptions", "confidence_basis", "reader_status", "reading_contract",
    "citation_coverage", "metadata", "verifiability_reason", "notes",
})

IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,}")


def iter_human_strings(value: Any, key: str = "") -> Iterable[Tuple[str, str]]:
    """遍历 (key, text)：只产出人读字符串字段下的文本。

    metadata 整体豁免（资产元数据本来全是 schema 词汇）；豁免 key 下不再下钻，
    避免"豁免容器里塞正文"的绕过路径——那是人工编辑层的问题，不归本检查。
    """
    if isinstance(value, dict):
        for child_key, child in value.items():
            name = str(child_key)
            if name in EXEMPT_KEYS:
                continue
            yield from iter_human_strings(child, name)
    elif isinstance(value, list):
        for item in value:
            yield from iter_human_strings(item, key)
    elif isinstance(value, str):
        yield key, value


def leaked_tokens(text: str) -> List[str]:
    """返回文本中出现的内部字段名（词边界匹配，避免误伤普通英文单词）。"""
    found: List[str] = []
    for match in IDENTIFIER.finditer(text):
        token = match.group(0)
        if token in INTERNAL_TOKENS:
            found.append(token)
    return sorted(set(found))


def check_asset(path: Path, results_dir: Path) -> Dict[str, Any]:
    issues: List[Dict[str, str]] = []
    try:
        asset = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {
            "file": str(path),
            "error": f"{type(exc).__name__}: {exc}",
            "issues": [{"kind": "asset_parse_failed", "severity": "critical", "detail": f"资产无法解析：{exc}"}],
        }
    for key, text in iter_human_strings(asset):
        tokens = leaked_tokens(text)
        if tokens:
            issues.append(
                {
                    "kind": "projection_leak",
                    "severity": "critical",
                    "field": key,
                    "detail": f"人读字段 `{key}` 出现内部字段名 {tokens}：投影会把它展示给读者；改写正文或移入技术层字段。",
                    "excerpt": text[:120],
                }
            )
    return {"file": str(path), "issues": issues}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    if not results_dir.is_dir():
        raise SystemExit(f"结果目录不存在：{results_dir}")

    assets = []
    for path in asset_files(results_dir):
        result = check_asset(path, results_dir)
        result["file"] = str(Path(result["file"]).relative_to(results_dir)) if result.get("file") else ""
        assets.append(result)

    critical = [
        issue for asset in assets for issue in asset.get("issues", []) if issue.get("severity") == "critical"
    ]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "assets": assets,
        "summary": {
            "assets": len(assets),
            "critical": len(critical),
            "tokens_checked": len(INTERNAL_TOKENS),
        },
    }
    output = args.output or results_dir / "quality" / "projection-leak.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"projection-leak: assets={report['summary']['assets']} critical={report['summary']['critical']} -> {output}")
    for asset in assets:
        for issue in asset.get("issues", []):
            print(f"FAILED {asset.get('file')}: {issue.get('detail')}")
    return 1 if critical else 0


if __name__ == "__main__":
    raise SystemExit(main())
