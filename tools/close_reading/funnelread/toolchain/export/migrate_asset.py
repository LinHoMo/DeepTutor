#!/usr/bin/env python3
"""Migrate a FunnelRead asset between deterministic schema layers.

支持两条迁移：

- ``1.0 → 1.1``：升版本，并给 ``core_arguments[]`` 补稳定 ``argument_id``；
- ``1.1 → 1.2``：升版本，补 ``theme_tree``、``section_path``、
  ``confidence_basis``。1.2 的主题归并和主题摘要是语义判断，脚本不生成；
  必须由调用方提供 ``--theme-map``，否则只输出模板并退出 2。

1.0 → 1.1 的已知差异（依据 CHANGELOG 1.1）：
- ``schema_version`` 升为 ``1.1``；
- ``core_arguments[]`` 必须有稳定 ``argument_id``（``Sxxx-Axx``）。

1.1 → 1.2 的已知差异（依据 CHANGELOG 1.2）：
- 单文本 complete 资产必须有 ``theme_tree``，且覆盖全部论点；
- 每条 ``core_arguments`` 必须有 ``section_path``、``confidence``、
  ``confidence_basis``；``confidence=高`` 至少两个不同 ``source_refs``。

脚本只做可判定的事：主题名/摘要来自 ``--theme-map``，``section_path`` 来自
原文分块或显式映射，``confidence_basis`` 按引用数量与跨章情况生成。它不会
替资产编主题、改置信等级或补不存在的证据。

用法：
    python scripts/export/migrate_asset.py project/investing/single/01.json --dry-run
    python scripts/export/migrate_asset.py project/investing/single/01.json --in-place
    python scripts/export/migrate_asset.py asset.json --to 1.2 \\
        --theme-map asset.theme-map.json --results-dir project/investing
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REF_PATTERN = re.compile(r"^(S\d{3})#(C\d{3})-P\d{4}")


class MigrationError(ValueError):
    """迁移输入不满足确定性条件；调用方应修输入，而不是自动降级。"""


def source_id_of(data: Dict) -> Optional[str]:
    source_ids = (data.get("metadata") or {}).get("source_ids") or []
    return source_ids[0] if source_ids else None


def migrate(data: Dict) -> Dict:
    """1.0 → 1.1：只升版本、补 argument_id，不改正文。"""
    changes: List[str] = []
    source_id = source_id_of(data)
    if data.get("schema_version") != "1.1":
        changes.append(f"schema_version {data.get('schema_version')} -> 1.1")
        data["schema_version"] = "1.1"
    arguments = data.get("core_arguments") or []
    if source_id:
        for index, argument in enumerate(arguments, 1):
            if argument.get("argument_id"):
                continue
            existing = {item.get("argument_id") for item in arguments}
            candidate = f"{source_id}-A{index:02d}"
            while candidate in existing:
                index += 1
                candidate = f"{source_id}-A{index:02d}"
            argument["argument_id"] = candidate
            changes.append(f"core_arguments[{index - 1}].argument_id = {candidate}")
    return {"data": data, "changes": changes}


def _chapter_ids(refs: Sequence[str]) -> List[str]:
    chapters: List[str] = []
    for ref in refs:
        match = REF_PATTERN.match(ref)
        if match and match.group(2) not in chapters:
            chapters.append(match.group(2))
    return chapters


def _confidence_basis(argument: Dict) -> str:
    refs = list(dict.fromkeys(argument.get("source_refs") or []))
    chapters = _chapter_ids(refs)
    confidence = argument.get("confidence")
    if confidence == "高":
        return "至少两个直接段落支持，且未发现未处理的反证。"
    if confidence == "低":
        return "仅有间接证据、概括性转述或结构/OCR 存疑，需回原文复核。"
    if len(refs) >= 2 and len(chapters) >= 2:
        return "跨章有直接证据，但属于同一本书内的相互印证，未形成独立来源验证。"
    if len(refs) >= 2:
        return "同一章内多处直接证据，缺少跨章或独立来源复核。"
    return "仅一个直接段落支持，属于单一证据。"


def _load_section_paths_from_results(results_dir: Path) -> Tuple[Dict[str, List[str]], Dict[Tuple[str, str], List[str]]]:
    by_ref: Dict[str, List[str]] = {}
    by_chapter: Dict[Tuple[str, str], List[str]] = {}
    for manifest_path in sorted((results_dir / "extracted").glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        source_id = manifest.get("source_id")
        parents_path = manifest_path.parent / "parents.jsonl"
        if not source_id or not parents_path.is_file():
            continue
        for line in parents_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            path = list(row.get("section_path") or [])
            if not path and row.get("chapter_title"):
                path = [row["chapter_title"]]
            if not path:
                continue
            chapter_id = row.get("chapter_id")
            if chapter_id:
                by_chapter.setdefault((source_id, chapter_id), path)
            for ref in row.get("source_refs") or []:
                by_ref.setdefault(ref, path)
    return by_ref, by_chapter


def _section_paths_from_map(theme_map: Dict) -> Dict[str, List[str]]:
    raw = theme_map.get("section_paths") or {}
    if not isinstance(raw, dict):
        raise MigrationError("theme-map.section_paths 必须是对象：argument_id -> 标题链")
    paths: Dict[str, List[str]] = {}
    for argument_id, path in raw.items():
        if not isinstance(path, list) or not path or not all(isinstance(item, str) and item.strip() for item in path):
            raise MigrationError(f"theme-map.section_paths[{argument_id}] 必须是非空字符串数组")
        paths[argument_id] = list(path)
    return paths


def build_theme_map_template(data: Dict, results_dir: Optional[Path] = None) -> Dict:
    """生成可编辑模板；不在模板里编造主题。"""
    arguments = data.get("core_arguments") or []
    by_ref, by_chapter = _load_section_paths_from_results(results_dir) if results_dir else ({}, {})
    template_arguments = []
    section_paths: Dict[str, List[str]] = {}
    for argument in arguments:
        argument_id = argument.get("argument_id")
        path: List[str] = list(argument.get("section_path") or [])
        if not path:
            for ref in argument.get("source_refs") or []:
                if ref in by_ref:
                    path = by_ref[ref]
                    break
        if not path:
            source_id = source_id_of(data)
            for ref in argument.get("source_refs") or []:
                match = REF_PATTERN.match(ref)
                if match and source_id:
                    candidate = by_chapter.get((source_id, match.group(2)))
                    if candidate:
                        path = candidate
                        break
        if path:
            section_paths[argument_id] = path
        template_arguments.append(
            {
                "argument_id": argument_id,
                "argument": argument.get("argument"),
                "confidence": argument.get("confidence"),
                "source_refs": argument.get("source_refs") or [],
                "section_path": path or None,
            }
        )
    return {
        "schema_version": "1.0",
        "source_id": source_id_of(data),
        "instructions": (
            "把 arguments 按语义主题分组填入 themes；每个 argument_id 必须且只能出现一次。"
            "theme 与 summary 必须由写作者判断，脚本不会自动生成。"
        ),
        "themes": [],
        "arguments": template_arguments,
        "section_paths": section_paths,
    }


def _validate_theme_map(data: Dict, theme_map: Dict) -> List[Dict]:
    if not isinstance(theme_map, dict):
        raise MigrationError("theme-map 必须是 JSON 对象")
    source_id = source_id_of(data)
    map_source = theme_map.get("source_id")
    if map_source and source_id and map_source != source_id:
        raise MigrationError(f"theme-map.source_id={map_source} 与资产 source_id={source_id} 不一致")
    themes = theme_map.get("themes")
    if not isinstance(themes, list) or not themes:
        raise MigrationError("theme-map.themes 必须是非空数组；脚本不自动编主题")
    argument_ids = {argument.get("argument_id") for argument in data.get("core_arguments") or []}
    if None in argument_ids:
        raise MigrationError("资产存在缺少 argument_id 的论点；先执行 1.0 → 1.1")
    seen: Dict[str, str] = {}
    names: set = set()
    validated: List[Dict] = []
    for index, theme in enumerate(themes):
        path = f"theme-map.themes[{index}]"
        if not isinstance(theme, dict):
            raise MigrationError(f"{path} 必须是对象")
        for key in ("theme", "summary"):
            if not isinstance(theme.get(key), str) or not theme[key].strip():
                raise MigrationError(f"{path}.{key} 必须是非空字符串")
        if theme["theme"] in names:
            raise MigrationError(f"{path}.theme 重复：{theme['theme']}")
        names.add(theme["theme"])
        ids = theme.get("argument_ids")
        if not isinstance(ids, list) or not ids:
            raise MigrationError(f"{path}.argument_ids 必须是非空数组")
        for argument_id in ids:
            if argument_id not in argument_ids:
                raise MigrationError(f"{path}.argument_ids 引用未知论点：{argument_id}")
            if argument_id in seen:
                raise MigrationError(f"论点 {argument_id} 同时出现在主题 {seen[argument_id]} 与 {theme['theme']}")
            seen[argument_id] = theme["theme"]
        validated.append({"theme": theme["theme"].strip(), "summary": theme["summary"].strip(), "argument_ids": list(ids)})
    missing = sorted(argument_ids - set(seen))
    if missing:
        raise MigrationError(f"theme-map 未覆盖全部论点：{', '.join(missing)}")
    return validated


def migrate_to_1_2(data: Dict, theme_map: Dict, results_dir: Optional[Path] = None) -> Dict:
    """1.1 → 1.2：主题来自 theme-map，路径来自原文或显式映射。"""
    changes: List[str] = []
    if data.get("schema_version") == "1.2":
        return {"data": data, "changes": []}
    if data.get("schema_version") != "1.1":
        raise MigrationError("--to 1.2 只接受 schema 1.1 资产；1.0 请先执行 1.0 → 1.1")
    if data.get("theme_tree"):
        raise MigrationError("资产已有 theme_tree；不覆盖既有主题层级")
    validated_themes = _validate_theme_map(data, theme_map)
    explicit_paths = _section_paths_from_map(theme_map)
    unknown_path_ids = sorted(set(explicit_paths) - {argument.get("argument_id") for argument in data.get("core_arguments") or []})
    if unknown_path_ids:
        raise MigrationError(f"theme-map.section_paths 引用未知论点：{', '.join(unknown_path_ids)}")
    by_ref, by_chapter = _load_section_paths_from_results(results_dir) if results_dir else ({}, {})
    source_id = source_id_of(data)
    arguments = data.get("core_arguments") or []
    by_id = {argument.get("argument_id"): argument for argument in arguments}

    for argument in arguments:
        argument_id = argument.get("argument_id")
        refs = list(dict.fromkeys(argument.get("source_refs") or []))
        if not refs:
            raise MigrationError(f"{argument_id} 没有 source_refs，无法生成 1.2 资产")
        if argument.get("confidence") not in ("高", "中", "低"):
            raise MigrationError(f"{argument_id} 缺少合法 confidence；1.2 不接受空值")
        if argument.get("confidence") == "高" and len(refs) < 2:
            raise MigrationError(f"{argument_id} confidence=高 但只有 {len(refs)} 个 source_refs；先补证据或人工降级")
        path = list(argument.get("section_path") or [])
        if not path:
            path = explicit_paths.get(argument_id, [])
        if not path:
            for ref in refs:
                if ref in by_ref:
                    path = by_ref[ref]
                    break
        if not path:
            for ref in refs:
                match = REF_PATTERN.match(ref)
                if match and source_id:
                    candidate = by_chapter.get((source_id, match.group(2)))
                    if candidate:
                        path = candidate
                        break
        if not path:
            raise MigrationError(f"{argument_id} 缺少 section_path；用 theme-map.section_paths 或 --results-dir 提供")
        if argument.get("section_path") != path:
            argument["section_path"] = path
            changes.append(f"{argument_id}.section_path = {' > '.join(path)}")
        if not argument.get("confidence_basis"):
            argument["confidence_basis"] = _confidence_basis(argument)
            changes.append(f"{argument_id}.confidence_basis 已按引用数量生成")

    theme_rows = []
    for theme in validated_themes:
        selected = [by_id[argument_id] for argument_id in theme["argument_ids"]]
        refs: List[str] = []
        for argument in selected:
            for ref in argument.get("source_refs") or []:
                if ref not in refs:
                    refs.append(ref)
        chapters = _chapter_ids(refs)
        if not chapters:
            raise MigrationError(f"主题「{theme['theme']}」的论点没有 Cxxx 引用，无法生成 chapter_ids")
        theme_rows.append(
            {
                "theme": theme["theme"],
                "summary": theme["summary"],
                "chapter_ids": chapters,
                "argument_ids": theme["argument_ids"],
                "source_refs": refs,
            }
        )
    data["theme_tree"] = theme_rows
    data["schema_version"] = "1.2"
    changes.append(f"theme_tree = {len(theme_rows)} 个主题，覆盖 {sum(len(theme['argument_ids']) for theme in theme_rows)} 条论点")
    changes.append("schema_version 1.1 -> 1.2")
    return {"data": data, "changes": changes}


def _template_path(asset: Path) -> Path:
    return asset.with_name(f"{asset.stem}.theme-map.template.json")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", type=Path)
    parser.add_argument("--in-place", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--to", choices=("1.1", "1.2"), default="1.1", help="目标 schema；默认 1.1，保持旧行为")
    parser.add_argument("--theme-map", type=Path, help="1.2 迁移的主题映射；不提供则输出模板并退出 2")
    parser.add_argument("--results-dir", type=Path, help="从 extracted/*/parents.jsonl 解析 section_path")
    args = parser.parse_args(argv)

    data = json.loads(args.asset.read_text(encoding="utf-8"))
    if args.to == "1.2":
        if data.get("schema_version") == "1.2":
            print(f"{args.asset}: 已经是 1.2，无需迁移")
            return 0
        if data.get("schema_version") == "1.0":
            data = migrate(data)["data"]
            print(f"{args.asset}: 先在内存中补齐 1.1 的 argument_id；未写回 1.0 文件")
        if not args.theme_map:
            template = build_theme_map_template(data, args.results_dir)
            template_path = _template_path(args.asset)
            if not args.dry_run:
                template_path.write_text(json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"{args.asset}: 1.2 迁移需要主题判断，未写资产。")
            print(f"  已生成模板：{template_path}")
            print("  填好 themes 后重新运行：--to 1.2 --theme-map <模板>")
            return 2
        try:
            theme_map = json.loads(args.theme_map.read_text(encoding="utf-8"))
            result = migrate_to_1_2(data, theme_map, args.results_dir)
        except (OSError, json.JSONDecodeError, MigrationError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
    else:
        if data.get("schema_version") in ("1.2", "1.3"):
            print(f"错误：{args.asset} 已是 {data.get('schema_version')}，不降级到 1.1；如需检查请用 --to 1.2", file=sys.stderr)
            return 2
        result = migrate(data)

    if args.dry_run:
        print(f"{args.asset}: {len(result['changes'])} change(s)")
        for change in result["changes"]:
            print(f"  - {change}")
        return 0
    target = args.asset if args.in_place else (args.output or args.asset.with_suffix(".migrated.json"))
    payload = json.dumps(result["data"], ensure_ascii=False, indent=2) + "\n"
    if args.in_place:
        # 原地覆盖唯一真源前先留备份，再用临时文件 + os.replace 原子替换，
        # 避免中途失败留下半截 JSON。
        backup = target.with_suffix(target.suffix + ".bak")
        backup.write_bytes(target.read_bytes())
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(temp, target)
        print(f"{args.asset}: 原文件已备份到 {backup}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(temp, target)
    print(f"{args.asset} -> {target} ({len(result['changes'])} change(s))")
    for change in result["changes"]:
        print(f"  - {change}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
