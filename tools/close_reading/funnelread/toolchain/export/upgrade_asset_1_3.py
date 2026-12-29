#!/usr/bin/env python3
"""把 1.2 单书资产升级到 1.3：补阅读契约、章节处置和论点性质。

这是**迁移辅助**，不是自动语义判断：
- `--statement-map` 必须显式给出每个论点的 `原文主张/综合归纳/解读`；
- `--scope` 必须声明 full 还是 thematic；
- 综合/解读如果没写 `basis_refs`，默认复用 `source_refs`，但仍需人工复核；
- 迁移只生成章节处置骨架：已引用章节标 read_cited，空章标 empty，
  其余按 reading_mode 标 inherited_unverified（增量）或 not_read（fresh）。
  它不会替你把未读章节标成已读。

用法：
    python scripts/export/upgrade_asset_1_3.py \
      --asset single/01.json --extract-dir extracted/epub \
      --statement-map statement-map.json --scope thematic \
      --reading-mode incremental --inherited-from v1 \
      --output single/01-1.3.json --write-disposition
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import iter_arguments, ref_chapter  # noqa: E402


def read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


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

def load_parents(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.is_file():
        raise ValueError(f"parents.jsonl 不存在：{path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def chapter_text(rows: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    chapters: Dict[str, str] = {}
    for row in rows:
        chapter_id = str(row.get("chapter_id") or "")
        if not chapter_id:
            continue
        chapters[chapter_id] = chapters.get(chapter_id, "") + "\n" + str(row.get("text") or "")
    return chapters


def cited_by_map(asset: Dict[str, Any]) -> Dict[str, List[str]]:
    result: Dict[str, List[str]] = {}
    for argument in iter_arguments(asset):
        argument_id = str(argument.get("argument_id") or "")
        for ref in argument.get("source_refs") or []:
            chapter = ref_chapter(str(ref))
            if chapter:
                result.setdefault(chapter, []).append(argument_id)
    return {chapter: sorted(set(ids)) for chapter, ids in result.items()}


def build_coverage(chapters: Dict[str, str], cited: Set[str]) -> Dict[str, Any]:
    with_text = sorted(chapter for chapter, text in chapters.items() if text.strip())
    return {
        "chapters_with_text": len(with_text),
        "chapters_cited": len(cited & set(with_text)),
        "cited_ratio": round(len(cited & set(with_text)) / len(with_text), 4) if with_text else 0.0,
        "uncited_chapters": [chapter for chapter in with_text if chapter not in cited],
    }


def build_disposition(
    source_id: str,
    manifest_hash: str,
    chapters: Dict[str, str],
    cited: Dict[str, List[str]],
    reading_mode: str,
) -> Dict[str, Any]:
    rows = []
    for chapter_id in sorted(chapters):
        has_text = bool(chapters[chapter_id].strip())
        if not has_text:
            rows.append({"chapter_id": chapter_id, "status": "empty", "reason": "无正文字段"})
        elif chapter_id in cited:
            rows.append(
                {
                    "chapter_id": chapter_id,
                    "status": "read_cited",
                    "cited_by": cited[chapter_id],
                }
            )
        elif reading_mode == "incremental":
            rows.append(
                {
                    "chapter_id": chapter_id,
                    "status": "inherited_unverified",
                    "reason": "继承旧版阅读；本版未逐章复核，也未进入论点。",
                }
            )
        else:
            rows.append(
                {
                    "chapter_id": chapter_id,
                    "status": "not_read",
                    "reason": "本次未读；如声明 full，必须补读后再发布。",
                }
            )
    return {
        "source_id": source_id,
        "source_manifest_sha256": manifest_hash,
        "chapters": rows,
    }


def upgrade(
    asset: Dict[str, Any],
    extract_dir: Path,
    statement_map: Dict[str, str],
    scope: str,
    reading_mode: str,
    inherited_from: str,
    reader_status: str,
    target_themes: List[str],
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    if asset.get("schema_version") != "1.2":
        raise ValueError(f"只接受 schema 1.2；当前 {asset.get('schema_version')}")
    if scope not in {"full", "thematic"}:
        raise ValueError("scope 必须是 full 或 thematic")
    if reading_mode not in {"fresh", "incremental"}:
        raise ValueError("reading_mode 必须是 fresh 或 incremental")
    source_ids = (asset.get("metadata") or {}).get("source_ids") or []
    if len(source_ids) != 1:
        raise ValueError("1.3 阅读契约迁移只支持单书资产")
    source_id = str(source_ids[0])
    parents = load_parents(extract_dir / "parents.jsonl")
    chapters = chapter_text(parents)
    cited = cited_by_map(asset)
    if not chapters:
        raise ValueError("parents.jsonl 没有 chapter_id")
    missing_statements = [argument.get("argument_id") for argument in iter_arguments(asset) if argument.get("argument_id") not in statement_map]
    if missing_statements:
        raise ValueError("statement-map 未覆盖论点：" + ", ".join(str(item) for item in missing_statements))
    invalid = sorted({value for value in statement_map.values() if value not in {"原文主张", "综合归纳", "解读"}})
    if invalid:
        raise ValueError("statement-map 含非法取值：" + ", ".join(invalid))

    for argument in iter_arguments(asset):
        argument_id = str(argument.get("argument_id"))
        argument["statement_type"] = statement_map[argument_id]
        if argument["statement_type"] != "原文主张" and not argument.get("basis_refs"):
            argument["basis_refs"] = list(argument.get("source_refs") or [])
    themes = target_themes or [str(theme.get("theme")) for theme in asset.get("theme_tree") or []]
    manifest_hash = sha256(extract_dir / "manifest.json")
    cited_set = set(cited)
    citation = build_coverage(chapters, cited_set)
    metadata = asset.setdefault("metadata", {})
    metadata.pop("semantic_coverage", None)
    metadata["citation_coverage"] = citation
    metadata["reader_status"] = reader_status
    metadata["reading_contract"] = {
        "scope": scope,
        "reading_mode": reading_mode,
        "target_chapters": sorted(cited_set) if scope == "thematic" else [],
        "target_themes": themes if scope == "thematic" else [],
        "chapter_disposition_file": "quality/chapter-disposition.json",
        "source_manifest_sha256": manifest_hash,
    }
    if reading_mode == "incremental":
        metadata["reading_contract"]["inherited_from"] = inherited_from
    asset["schema_version"] = "1.3"
    disposition = build_disposition(source_id, manifest_hash, chapters, cited, reading_mode)
    return asset, disposition


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset", type=Path, required=True)
    parser.add_argument("--extract-dir", type=Path, required=True)
    parser.add_argument("--statement-map", type=Path, required=True)
    parser.add_argument("--scope", choices=("full", "thematic"), required=True)
    parser.add_argument("--reading-mode", choices=("fresh", "incremental"), required=True)
    parser.add_argument("--inherited-from", default="v1")
    parser.add_argument("--reader-status", choices=("not_tested", "selftest", "blind"), default="not_tested")
    parser.add_argument("--target-themes", default="", help="逗号分隔；默认全部 theme_tree")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--write-disposition", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    if args.output.exists() and not args.force:
        raise SystemExit(f"输出已存在：{args.output}；加 --force 覆盖")
    try:
        asset = read_json(args.asset)
        statement_map = read_json(args.statement_map)
        themes = [item.strip() for item in args.target_themes.split(",") if item.strip()]
        upgraded, disposition = upgrade(
            asset,
            args.extract_dir,
            statement_map,
            args.scope,
            args.reading_mode,
            args.inherited_from,
            args.reader_status,
            themes,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(upgraded, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.write_disposition:
        path = args.extract_dir / "quality" / "chapter-disposition.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(disposition, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"disposition={path}")
    print(f"asset={args.output} schema={upgraded['schema_version']} args={len(upgraded.get('core_arguments') or [])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
