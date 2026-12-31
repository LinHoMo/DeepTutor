"""阅读契约与章节处置校验。

`reading_coverage` 只证明父块被加载，`citation_coverage` 只证明论点引用了哪些章；
两者都不等于“这本书读了多少”。本模块读 `metadata.reading_contract` 与
`quality/chapter-disposition.json`，把每一章标成 read_cited / read_background /
read_excluded / not_read / inherited_unverified / empty，并据此判断：

- full：所有有正文章节必须已读并处置，不能 not_read / inherited_unverified；
- thematic：target_chapters 必须全部读完；范围外可未读，但必须逐章说明。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from lib.asset_metrics import (
    argument_refs,
    find_extract_dir,
    iter_arguments,
    load_json,
    ref_chapter,
    refs_chapters,
    sha256_file,
)

DISPOSITION_STATUSES = {
    "read_cited",
    "read_background",
    "read_excluded",
    "not_read",
    "inherited_unverified",
    "empty",
}
READ_STATUSES = {"read_cited", "read_background", "read_excluded"}
CHAPTER_ID_RE = re.compile(r"^C\d{3}$")


def asset_source_ids(asset: Dict[str, Any]) -> List[str]:
    ids = (asset.get("metadata") or {}).get("source_ids") or []
    return [str(item) for item in ids if isinstance(item, str)]


def asset_argument_ids(asset: Dict[str, Any]) -> Set[str]:
    return {str(argument.get("argument_id")) for argument in iter_arguments(asset) if argument.get("argument_id")}


def cited_chapters(asset: Dict[str, Any]) -> Set[str]:
    return refs_chapters(
        ref
        for argument in iter_arguments(asset)
        for ref in argument_refs(argument)
    )


def _chapters_from_parents(extract_dir: Path) -> Dict[str, Dict[str, Any]]:
    """return chapter_id -> {text, empty} from parents.jsonl."""
    chapters: Dict[str, Dict[str, Any]] = {}
    path = extract_dir / "parents.jsonl"
    if not path.is_file():
        return chapters
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        chapter_id = row.get("chapter_id")
        if not chapter_id:
            continue
        entry = chapters.setdefault(str(chapter_id), {"text": ""})
        entry["text"] += "\n" + str(row.get("text") or "")
    return chapters


def _load_disposition(extract_dir: Path, filename: str) -> Optional[Dict[str, Any]]:
    path = extract_dir / filename
    if not path.is_file():
        return None
    return load_json(path)


def _issue(kind: str, severity: str, detail: str, **extra: Any) -> Dict[str, Any]:
    item = {"kind": kind, "severity": severity, "detail": detail}
    item.update(extra)
    return item


def claim_conversion_review(asset: Dict[str, Any], results_dir: Path, source_id: str, threshold: int = 5) -> Dict[str, Any]:
    """核对「章节 claim 数」与「最终资产引用数」，把整章零引用列为 review。

    阅读契约只要求"读过并处置"，`citation_coverage` 只数"哪些章被引用"；
    两者之间有一段落差：某章抽出了十几条 claim，却一条都没进任何论点，
    状态仍可合法写作 `read_background`。本函数只做诊断，不参与 pass/fail。
    """
    inventory_path = results_dir / "quality" / "claim-inventory.json"
    if not inventory_path.is_file():
        return {"available": False, "note": "缺少 quality/claim-inventory.json，无法核对章节 claim 的产出率"}
    try:
        inventory = load_json(inventory_path)
    except (OSError, ValueError) as exc:
        return {"available": False, "note": f"claim-inventory.json 无法解析：{type(exc).__name__}: {exc}"}

    chapters = ((inventory.get("sources") or {}).get(source_id) or {})
    if not chapters:
        return {"available": False, "note": f"claim-inventory.json 未登记 {source_id}"}

    refs_by_chapter: Dict[str, int] = {}
    for argument in iter_arguments(asset):
        for ref in argument_refs(argument):
            chapter = ref_chapter(ref)
            if chapter:
                refs_by_chapter[chapter] = refs_by_chapter.get(chapter, 0) + 1

    disposition_reasons: Dict[str, str] = {}
    contract = (asset.get("metadata") or {}).get("reading_contract") or {}
    disposition_file = str(contract.get("chapter_disposition_file") or "")
    if disposition_file:
        extract_dir = find_extract_dir(results_dir, source_id)
        if extract_dir:
            try:
                payload = load_json(extract_dir / disposition_file)
            except (OSError, ValueError):
                payload = {}
            for row in payload.get("chapters") or []:
                chapter = str(row.get("chapter_id") or "").split("#")[-1]
                if chapter:
                    disposition_reasons[chapter] = str(row.get("reason") or "")

    template_fragments = ("作为背景吸收，未单独支撑全书级论点",)
    zero_ref: List[Dict[str, Any]] = []
    total_claims = 0
    chapters_with_output = 0
    for chapter_id, item in chapters.items():
        claims = int(item.get("claims") or 0)
        total_claims += claims
        refs = refs_by_chapter.get(chapter_id, 0)
        if refs:
            chapters_with_output += 1
        if claims >= threshold and refs == 0:
            reason = disposition_reasons.get(chapter_id, "")
            acknowledged = bool(reason) and len(reason) >= 20 and not any(frag in reason for frag in template_fragments)
            zero_ref.append(
                {
                    "chapter_id": chapter_id,
                    "claims": claims,
                    "refs": 0,
                    "acknowledged": acknowledged,
                    "reason": reason or None,
                    "sample_claim_ids": list(item.get("claim_ids") or [])[:6],
                }
            )
    zero_ref.sort(key=lambda row: (-row["claims"], row["chapter_id"]))
    unacknowledged = [row for row in zero_ref if not row["acknowledged"]]
    return {
        "available": True,
        "inventory": str(inventory_path),
        "threshold": threshold,
        "chapters_in_inventory": len(chapters),
        "claims_total": total_claims,
        "chapters_with_any_ref": chapters_with_output,
        "claims_to_cited_chapters_rate": round(chapters_with_output / len(chapters), 4) if chapters else 0.0,
        "zero_ref_chapters": zero_ref,
        "unacknowledged_count": len(unacknowledged),
        "note": "零引用不等于漏读：短章或同主题重复章节可以合理地只作背景。但 claim 数多的章必须在处置文件里给出具体理由（not acknowledged 即视为未解释）。本项只列 review，不影响门禁。",
    }


def validate_asset_contract(asset: Dict[str, Any], results_dir: Path) -> Dict[str, Any]:
    schema_version = str(asset.get("schema_version") or "")
    mode = str(asset.get("mode") or "single")
    source_ids = asset_source_ids(asset)
    base = {
        "file": "",
        "mode": mode,
        "schema_version": schema_version,
        "source_ids": source_ids,
        "applicable": mode == "single",
        "issues": [],
    }
    if mode != "single":
        base["note"] = "多文本资产暂不适用单书阅读契约；0.13 改为从单书 release 派生后再校验。"
        base["pass"] = True
        return base

    contract = (asset.get("metadata") or {}).get("reading_contract")
    if not isinstance(contract, dict):
        severity = "critical" if schema_version == "1.3" else "warning"
        base["issues"].append(
            _issue(
                "reading_contract_missing",
                severity,
                "schema 1.3 必须声明 metadata.reading_contract；旧资产可先按 legacy 处理",
            )
        )
        base["pass"] = severity != "critical"
        return base

    source_id = source_ids[0] if source_ids else ""
    extract_dir = find_extract_dir(results_dir, source_id) if source_id else None
    if not extract_dir:
        base["issues"].append(_issue("reading_contract_extract", "critical", f"找不到 {source_id} 的 extracted/*/manifest.json"))
        base["pass"] = False
        return base

    manifest_path = extract_dir / "manifest.json"
    manifest_hash = sha256_file(manifest_path)
    contract_manifest_hash = str(contract.get("source_manifest_sha256") or "").upper()
    if contract_manifest_hash != manifest_hash:
        base["issues"].append(
            _issue(
                "reading_contract_source_hash",
                "critical",
                f"reading_contract.source_manifest_sha256={contract_manifest_hash or '空'} != manifest {manifest_hash}",
            )
        )

    filename = str(contract.get("chapter_disposition_file") or "")
    disposition = _load_disposition(extract_dir, filename) if filename else None
    if not disposition:
        base["issues"].append(_issue("chapter_disposition_missing", "critical", f"缺少章节处置文件：{filename or '未声明'}"))
        base["pass"] = False
        return base

    if str(disposition.get("source_id") or "") != source_id:
        base["issues"].append(
            _issue(
                "chapter_disposition_source",
                "critical",
                f"章节处置 source_id={disposition.get('source_id')} != 资产 {source_id}",
            )
        )
    disposition_hash = str(disposition.get("source_manifest_sha256") or "").upper()
    if disposition_hash != manifest_hash:
        base["issues"].append(
            _issue(
                "chapter_disposition_source_hash",
                "critical",
                "章节处置 source_manifest_sha256 与 manifest 不一致",
            )
        )

    chapters = _chapters_from_parents(extract_dir)
    entries = disposition.get("chapters") or []
    if not isinstance(entries, list):
        base["issues"].append(_issue("chapter_disposition_shape", "critical", "章节处置 chapters 必须是数组"))
        base["pass"] = False
        return base
    by_chapter: Dict[str, Dict[str, Any]] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            base["issues"].append(_issue("chapter_disposition_entry", "critical", f"chapters[{index}] 必须是对象"))
            continue
        chapter_id = str(entry.get("chapter_id") or "")
        if not CHAPTER_ID_RE.match(chapter_id):
            base["issues"].append(_issue("chapter_disposition_id", "critical", f"chapters[{index}].chapter_id 非法：{chapter_id}"))
            continue
        if chapter_id in by_chapter:
            base["issues"].append(_issue("chapter_disposition_duplicate", "critical", f"章节重复处置：{chapter_id}"))
            continue
        by_chapter[chapter_id] = entry

    statuses: Dict[str, str] = {}
    target_chapters = {str(item) for item in contract.get("target_chapters") or []}
    scope = str(contract.get("scope") or "")
    reading_mode = str(contract.get("reading_mode") or "")
    argument_ids = asset_argument_ids(asset)
    cited = cited_chapters(asset)

    unknown_targets = sorted(target_chapters - set(chapters))
    if unknown_targets:
        base["issues"].append(_issue("reading_contract_target_unknown", "critical", "target_chapters 含未知章节：" + ", ".join(unknown_targets)))

    for chapter_id, chapter in sorted(chapters.items()):
        entry = by_chapter.get(chapter_id)
        has_text = bool(str(chapter.get("text") or "").strip())
        if not entry:
            base["issues"].append(_issue("chapter_disposition_missing_entry", "critical", f"章节未处置：{chapter_id}"))
            continue
        status = str(entry.get("status") or "")
        statuses[chapter_id] = status
        if status not in DISPOSITION_STATUSES:
            base["issues"].append(_issue("chapter_disposition_status", "critical", f"{chapter_id} status 非法：{status}"))
            continue
        if has_text and status == "empty":
            base["issues"].append(_issue("chapter_disposition_empty_mismatch", "critical", f"{chapter_id} 有正文却标 empty"))
        if not has_text and status != "empty":
            base["issues"].append(_issue("chapter_disposition_nonempty_mismatch", "warning", f"{chapter_id} 无正文却标 {status}"))
        if status == "read_cited":
            cited_by = [str(item) for item in entry.get("cited_by") or []]
            if not cited_by:
                base["issues"].append(_issue("chapter_disposition_cited_by", "warning", f"{chapter_id} read_cited 但没有 cited_by"))
            unknown = sorted(set(cited_by) - argument_ids)
            if unknown:
                base["issues"].append(_issue("chapter_disposition_cited_by_unknown", "warning", f"{chapter_id} cited_by 含未知论点：{', '.join(unknown)}"))
            if chapter_id not in cited:
                base["issues"].append(_issue("chapter_disposition_cited_mismatch", "warning", f"{chapter_id} 标 read_cited，但资产中没有论点直接引用它"))
        elif status in {"read_background", "read_excluded", "not_read", "inherited_unverified"}:
            reason = str(entry.get("reason") or "").strip()
            if not reason:
                base["issues"].append(_issue("chapter_disposition_reason", "warning", f"{chapter_id} 标 {status} 但没有 reason"))

    unknown_entries = sorted(set(by_chapter) - set(chapters))
    if unknown_entries:
        base["issues"].append(_issue("chapter_disposition_unknown", "warning", "处置文件含 parents 中不存在的章节：" + ", ".join(unknown_entries)))

    if scope == "full":
        bad = [chapter for chapter, entry in by_chapter.items() if str(entry.get("status")) in {"not_read", "inherited_unverified"}]
        if bad:
            base["issues"].append(
                _issue(
                    "reading_contract_full_unread",
                    "critical",
                    f"full 模式仍有 {len(bad)} 章未读/继承未复核：" + ", ".join(bad[:10]),
                )
            )
    elif scope == "thematic":
        if not target_chapters:
            base["issues"].append(_issue("reading_contract_targets", "critical", "thematic 模式 target_chapters 不能为空"))
        unread_targets = sorted(
            chapter
            for chapter in target_chapters
            if statuses.get(chapter) not in READ_STATUSES
        )
        if unread_targets:
            base["issues"].append(
                _issue(
                    "reading_contract_target_unread",
                    "critical",
                    "目标章节未读完：" + ", ".join(unread_targets),
                )
            )
    else:
        base["issues"].append(_issue("reading_contract_scope", "critical", f"scope 非法：{scope}"))

    if reading_mode == "incremental" and not str(contract.get("inherited_from") or "").strip():
        base["issues"].append(_issue("reading_contract_inherited", "critical", "incremental 模式必须声明 inherited_from"))

    target_themes = [str(item) for item in contract.get("target_themes") or []]
    known_themes = {str(theme.get("theme")) for theme in (asset.get("theme_tree") or []) if isinstance(theme, dict)}
    unknown_themes = sorted(set(target_themes) - known_themes)
    if unknown_themes:
        base["issues"].append(_issue("reading_contract_theme_unknown", "warning", "target_themes 含未知主题：" + ", ".join(unknown_themes)))

    coverage = (asset.get("metadata") or {}).get("citation_coverage") or (asset.get("metadata") or {}).get("semantic_coverage") or {}
    if coverage:
        cited_count = len(cited & set(chapters))
        if coverage.get("chapters_cited") not in (None, cited_count):
            base["issues"].append(
                _issue(
                    "citation_coverage_mismatch",
                    "warning",
                    f"citation_coverage.chapters_cited={coverage.get('chapters_cited')} != 复算 {cited_count}",
                )
            )
        uncited = set(str(item) for item in coverage.get("uncited_chapters") or [])
        computed_uncited = {chapter for chapter, chapter_data in chapters.items() if str(chapter_data.get("text") or "").strip()} - cited
        if uncited and uncited != computed_uncited:
            base["issues"].append(_issue("citation_coverage_uncited_mismatch", "warning", "citation_coverage.uncited_chapters 与复算不一致"))

    read_count = sum(1 for status in statuses.values() if status in READ_STATUSES)
    base.update(
        {
            "scope": scope,
            "reading_mode": reading_mode,
            "target_chapters": sorted(target_chapters),
            "target_themes": target_themes,
            "chapters": len(chapters),
            "chapters_read": read_count,
            "chapters_cited": len(cited & set(chapters)),
            "chapter_disposition": str(extract_dir / filename) if filename else None,
            "claim_conversion": claim_conversion_review(asset, results_dir, source_id),
            "pass": not any(issue["severity"] == "critical" for issue in base["issues"]),
        }
    )
    return base
