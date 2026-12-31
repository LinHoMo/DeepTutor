#!/usr/bin/env python3
"""对账 Markdown 交付稿与 JSON 资产。

交付稿只接受 `report-v1`：由 `scripts/render_report.py` 生成，frontmatter 带资产版本/哈希，
正文用 H3 论点 ID 与隐藏的 `funnelread:refs` 机器行。这里做投影校验：
版本、哈希、论点 ID、四个数量、引用集合与阅读边界都必须同源。
0.10.x 手写 legacy 格式已移除：发现即判失败，必须用渲染器重新生成。
multi 的选录论点是 `documents[].core_arguments`，投影按同一组论点 ID/引用校验。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import sha256_file as sha256  # noqa: E402  哈希唯一实现（兼容旧名）
from lib.source_registry import asset_files  # noqa: E402

REF_RE = re.compile(r"S\d{3}#[A-Za-z0-9.\-]+")
NUMBERED_RE = re.compile(r"^\s*(\d+)\.\s+")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
ARGUMENT_HEADING_RE = re.compile(r"^### (S\d{3}-A\d{2})\s+", re.M)
MACHINE_REF_RE = re.compile(r"<!--\s*funnelread:refs\s+(S\d{3}-A\d{2})\s+([^>]*?)\s*-->")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)
# P2-1：交付稿头部的"精读边界"块，必须与 JSON 的 reading_contract / citation_coverage / reader_status 同源。
# R6：新增 source=（来源完整性状态）——unknown 下不得断言拿到全文，这条要能被门禁核对。
BOUNDARY_RE = re.compile(
    r"\[READING-BOUNDARY\]\s*scope=(\w+)\s*chapters=(\d+)/(\d+)\s*ratio=([\d.]+)\s*reader=(\w+)"
    r"(?:\s+source=(\w+))?"
)


def expected_boundary(data: Dict[str, Any]) -> Dict[str, Any] | None:
    """从 JSON 资产生成期望的边界数据；无 reading_contract 的旧资产返回 None。"""
    metadata = data.get("metadata") or {}
    contract = metadata.get("reading_contract") or {}
    coverage = metadata.get("citation_coverage") or {}
    if not contract.get("scope"):
        return None
    return {
        "scope": str(contract.get("scope")),
        "chapters_cited": int(coverage.get("chapters_cited") or 0),
        "chapters_with_text": int(coverage.get("chapters_with_text") or 0),
        "cited_ratio": float(coverage.get("cited_ratio") or 0),
        "reader_status": str(metadata.get("reader_status") or "not_tested"),
        "source_status": str(metadata.get("extraction_status") or "unknown"),
    }


def check_boundary(markdown_path: Path, expected: Dict[str, Any] | None) -> Dict[str, Any]:
    if expected is None:
        return {"applicable": False, "ok": True, "reason": "旧资产无 reading_contract，跳过"}
    text = markdown_path.read_text(encoding="utf-8")
    match = BOUNDARY_RE.search(text)
    if not match:
        return {"applicable": True, "ok": False, "reason": "缺少 [READING-BOUNDARY] 声明块", "expected": expected}
    scope, cited, total, ratio, reader, source = match.groups()
    actual = {
        "scope": scope,
        "chapters_cited": int(cited),
        "chapters_with_text": int(total),
        "cited_ratio": float(ratio),
        "reader_status": reader,
        # R6：source= 缺省时视为未声明，与 JSON 的 unknown 不等 → 判不一致。
        # 旧交付稿（无 source=）需要重渲染，这与"改 JSON 后必须重渲染"同一条纪律。
        "source_status": source if source else "",
    }
    diffs = {key: {"markdown": actual[key], "json": expected[key]} for key in expected if actual[key] != expected[key]}
    return {"applicable": True, "ok": not diffs, "actual": actual, "expected": expected, "diffs": diffs}


def parse_scalar(raw: str) -> Any:
    raw = raw.strip()
    if not raw:
        return ""
    if raw[0] in {'"', "'"}:
        try:
            return json.loads(raw) if raw[0] == '"' else raw[1:-1]
        except json.JSONDecodeError:
            return raw
    if raw.startswith("[") or raw.startswith("{"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    if raw.lower() in {"true", "false"}:
        return raw.lower() == "true"
    try:
        return int(raw)
    except ValueError:
        return raw


def parse_frontmatter(text: str) -> Dict[str, Any]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}
    result: Dict[str, Any] = {}
    for line in match.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            continue
        key, raw = line.split(":", 1)
        result[key.strip()] = parse_scalar(raw)
    return result


def heading_range(lines: List[str], title: str) -> Optional[tuple[int, int]]:
    start = None
    level = 0
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line.strip())
        if not match:
            continue
        if start is None and match.group(2).strip().startswith(title):
            start = index + 1
            level = len(match.group(1))
            continue
        if start is not None and len(match.group(1)) <= level:
            return start, index
    return (start, len(lines)) if start is not None else None


def numbered_count(lines: List[str], start: int, end: int) -> int:
    return sum(1 for line in lines[start:end] if NUMBERED_RE.match(line))


def table_count(lines: List[str], start: int, end: int) -> int:
    count = 0
    for line in lines[start:end]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not cells or not cells[0]:
            continue
        if set(cells[0]) <= {"-", ":", " "}:
            continue
        if cells[0] in {"概念", "名称", "项目"}:
            continue
        count += 1
    return count


def concept_count(lines: List[str], start: int, end: int) -> int:
    """关键概念条数：2 列表格与 `- **术语**：定义` 列表都算。

    手机竖屏下 2 列表格的定义列要折 4–5 行，投影器改用列表；门禁必须同时
    接受两种版式，否则"换个版式就判 count_mismatch"会把可读性改进挡在门外。
    """
    table_rows = table_count(lines, start, end)
    if table_rows:
        return table_rows
    count = 0
    for line in lines[start:end]:
        stripped = line.strip()
        if re.match(r"^[-*]\s+\*\*[^*]+\*\*\s*[：:]", stripped):
            count += 1
    return count


def limitation_count(lines: List[str]) -> int:
    bounds = heading_range(lines, "边界与局限")
    if not bounds:
        return 0
    section = lines[bounds[0] : bounds[1]]
    started = False
    count = 0
    for line in section:
        stripped = line.strip()
        if stripped.startswith("**局限"):
            started = True
            continue
        if started and stripped.startswith("**解读"):
            break
        if started and NUMBERED_RE.match(line):
            count += 1
    return count


def selected_arguments(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flatten selected arguments from single or multi documents."""
    if data.get("mode") == "multi":
        return [
            argument
            for document in data.get("documents") or []
            for argument in document.get("core_arguments") or []
        ]
    return list(data.get("core_arguments") or [])


def json_counts(data: Dict[str, Any]) -> Dict[str, int]:
    if data.get("mode") == "multi":
        documents = data.get("documents", [])
        return {
            "arguments": sum(len(doc.get("core_arguments", [])) for doc in documents),
            "concepts": sum(len(doc.get("key_concepts", [])) for doc in documents),
            "actions": len(data.get("action_guide", [])),
            "limitations": len(data.get("limitations", [])),
        }
    return {
        "arguments": len(data.get("core_arguments", [])),
        "concepts": len(data.get("key_concepts", [])),
        "actions": len(data.get("action_guide", [])),
        "limitations": len(data.get("limitations", [])),
    }


def projection_counts(lines: List[str]) -> Dict[str, Any]:
    text = "\n".join(lines)
    argument_ids = ARGUMENT_HEADING_RE.findall(text)
    concepts = heading_range(lines, "关键概念")
    actions = heading_range(lines, "落地指南")
    return {
        "arguments": len(argument_ids),
        "argument_ids": argument_ids,
        "concepts": concept_count(lines, *concepts) if concepts else 0,
        "actions": numbered_count(lines, *actions) if actions else 0,
        "limitations": limitation_count(lines),
    }


def projection_refs(text: str) -> Dict[str, Set[str]]:
    result: Dict[str, Set[str]] = {}
    for match in MACHINE_REF_RE.finditer(text):
        argument_id = match.group(1)
        tokens = [
            token.rstrip("，。；、")
            for token in match.group(2).split()
            if token.startswith("S") and "#" in token
        ]
        result.setdefault(argument_id, set()).update(tokens)
    return result


def check_projection_pair(asset_path: Path, markdown_path: Path, data: Dict[str, Any]) -> Dict[str, Any]:
    text = markdown_path.read_text(encoding="utf-8")
    frontmatter = parse_frontmatter(text)
    lines = text.splitlines()
    expected = json_counts(data)
    actual = projection_counts(lines)
    metadata = data.get("metadata") or {}
    source_ids = metadata.get("source_ids") or []
    source_id = "MULTI" if data.get("mode") == "multi" else (str(source_ids[0]) if source_ids else "")
    arguments = selected_arguments(data)

    version_diffs: List[Dict[str, Any]] = []
    for field, expected_value in (
        ("source_id", source_id),
        ("asset_version", str(metadata.get("asset_version") or "unknown")),
        ("schema_version", str(data.get("schema_version") or "")),
        ("asset_sha256", sha256(asset_path)),
    ):
        actual_value = str(frontmatter.get(field) or "")
        if actual_value != expected_value:
            version_diffs.append({"field": field, "frontmatter": actual_value, "json": expected_value})

    count_diffs: List[Dict[str, Any]] = []
    for key in ("arguments", "concepts", "actions", "limitations"):
        if expected[key] != actual.get(key, 0):
            count_diffs.append({"field": key, "json": expected[key], "markdown": actual.get(key, 0)})
        declared = frontmatter.get(f"{key[:-1]}_count")
        if declared != expected[key]:
            count_diffs.append(
                {"field": f"frontmatter.{key[:-1]}_count", "json": expected[key], "markdown": declared}
            )

    id_diffs: List[Dict[str, Any]] = []
    expected_ids = [str(argument.get("argument_id")) for argument in arguments]
    actual_ids = [str(item) for item in actual.get("argument_ids") or []]
    duplicates = sorted({item for item in actual_ids if actual_ids.count(item) > 1})
    if duplicates:
        id_diffs.append({"field": "argument_id", "detail": f"duplicate headings: {duplicates}"})
    missing = [item for item in expected_ids if item not in actual_ids]
    extra = [item for item in actual_ids if item not in expected_ids]
    if missing:
        id_diffs.append({"field": "argument_id", "missing_in_markdown": missing})
    if extra:
        id_diffs.append({"field": "argument_id", "extra_in_markdown": extra})

    ref_diffs: List[Dict[str, Any]] = []
    machine = projection_refs(text)
    for argument in arguments:
        argument_id = str(argument.get("argument_id"))
        json_refs = {str(ref).strip() for ref in argument.get("source_refs", []) if str(ref).strip()}
        md_refs = machine.get(argument_id, set())
        missing_refs = sorted(json_refs - md_refs)
        extra_refs = sorted(md_refs - json_refs)
        if missing_refs or extra_refs:
            ref_diffs.append(
                {
                    "argument_id": argument_id,
                    "missing_in_markdown": missing_refs,
                    "extra_in_markdown": extra_refs,
                }
            )

    boundary = check_boundary(markdown_path, expected_boundary(data))
    if boundary.get("applicable") and not boundary.get("ok"):
        count_diffs.append({"field": "reading_boundary", "detail": boundary.get("reason") or boundary.get("diffs")})

    projection_issues = bool(version_diffs or id_diffs)
    return {
        "asset": str(asset_path),
        "markdown": str(markdown_path),
        "projection": "report-v1",
        "frontmatter": frontmatter,
        "json_counts": expected,
        "markdown_counts": {key: actual.get(key, 0) for key in ("arguments", "concepts", "actions", "limitations")},
        "count_diffs": count_diffs,
        "version_diffs": version_diffs,
        "id_diffs": id_diffs,
        "reference_diffs": ref_diffs,
        "reading_boundary": boundary,
        "projection_issues": projection_issues,
        "consistent": not count_diffs and not version_diffs and not id_diffs and not ref_diffs,
    }


def check_pair(asset_path: Path, markdown_path: Path) -> Dict[str, Any]:
    data = json.loads(asset_path.read_text(encoding="utf-8"))
    text = markdown_path.read_text(encoding="utf-8")
    if parse_frontmatter(text).get("funnelread_projection") == "report-v1":
        return check_projection_pair(asset_path, markdown_path, data)

    return {
        "asset": str(asset_path),
        "markdown": str(markdown_path),
        "projection": "legacy",
        "json_counts": json_counts(data),
        "markdown_counts": {},
        "count_diffs": [{"field": "projection", "json": "report-v1", "markdown": "legacy"}],
        "version_diffs": [],
        "id_diffs": [],
        "reference_diffs": [],
        "reading_boundary": {"applicable": False, "ok": True, "reason": "legacy 稿不做边界对账"},
        "projection_issues": True,
        "consistent": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--strict-refs", action="store_true", help="Markdown 引用覆盖也必须一致")
    parser.add_argument(
        "--require-strict-refs",
        action="store_true",
        help="P1-2：audit 档强制引用一致；发现漂移即失败（与 --strict-refs 等价，但语义上由门禁下发）。",
    )
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    if not results_dir.is_dir():
        raise SystemExit(f"结果目录不存在：{results_dir}")
    pairs: List[Dict[str, Any]] = []
    for asset in asset_files(results_dir):
        markdown = asset.with_suffix(".md")
        if not markdown.is_file():
            pairs.append(
                {
                    "asset": str(asset),
                    "markdown": str(markdown),
                    "projection": "missing",
                    "json_counts": json_counts(json.loads(asset.read_text(encoding="utf-8"))),
                    "markdown_counts": {},
                    "count_diffs": [{"field": "markdown", "json": "exists", "markdown": "missing"}],
                    "version_diffs": [],
                    "id_diffs": [],
                    "reference_diffs": [],
                    "projection_issues": True,
                    "consistent": False,
                }
            )
            continue
        pair = check_pair(asset, markdown)
        pairs.append(pair)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "assets": pairs,
        "summary": {
            "assets": len(pairs),
            "count_mismatch": sum(1 for pair in pairs if pair.get("count_diffs")),
            "reference_drift": sum(1 for pair in pairs if pair.get("reference_diffs")),
            "version_mismatch": sum(1 for pair in pairs if pair.get("version_diffs")),
            "projection_mismatch": sum(1 for pair in pairs if pair.get("projection_issues")),
            "legacy_assets": sum(1 for pair in pairs if pair.get("projection") == "legacy"),
        },
    }
    output = args.output or results_dir / "quality" / "report-consistency.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"report-consistency: assets={report['summary']['assets']} "
        f"count_mismatch={report['summary']['count_mismatch']} reference_drift={report['summary']['reference_drift']} "
        f"version_mismatch={report['summary']['version_mismatch']} projection_mismatch={report['summary']['projection_mismatch']} "
        f"-> {output}"
    )
    failed = bool(
        report["summary"]["count_mismatch"]
        or report["summary"]["version_mismatch"]
        or report["summary"]["projection_mismatch"]
    )
    if (args.strict_refs or args.require_strict_refs) and report["summary"]["reference_drift"]:
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
