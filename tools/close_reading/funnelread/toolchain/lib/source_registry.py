#!/usr/bin/env python3
"""来源发现与结果目录内路径解析的**唯一实现**。

历史教训：`discover_sources` 曾在 core/ 与各脚本里各写一份，"按 manifest 找目录"
与"按目录名猜 source_id"两种口径混用，换一本书就出现"有的脚本认得、有的不认得"。
现在所有来源发现都走这里：

- `discover_sources`：只认 `extracted/*/manifest.json` 里的 `source_id`，绝不硬编码书名目录；
- `source_content_paths`：在来源发现之上再要求 `content.md` 存在（引用/证据检查的入口）；
- `resolve_results_path`：相对路径只按**显式传入的 results-dir** 解析，不看进程 cwd。

`scripts/core/source_registry.py` 现在只是兼容 shim，新代码请 import 本模块。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List


def packs_directory(skill_root: Path, results_dir: Path) -> Path:
    """Data layout: project/<category> and packs/<category> share a parent."""
    results = Path(results_dir).resolve()
    if results.parent.name == "project":
        return results.parent.parent / "packs" / results.name
    return Path(skill_root) / "packs" / results.name


def asset_files(results_dir: Path) -> List[Path]:
    """资产 glob 的唯一实现：single/ 与 multi/ 下的 JSON，按路径排序。

    以前 8 处各写一遍 `sorted(glob("single/*.json")) + sorted(glob("multi/*.json"))`，
    顺序与范围一旦分叉，报告里的资产集合就对不上。

    2.0 个人项目把真源放在 ``asset/<sid>.json``。若 ``single/`` 与 ``multi/``
    都不存在，则回落到 ``asset/``——同一份真源只有一个家，投影层不为渲染再复制一份。
    """
    legacy = sorted((results_dir / "single").glob("*.json")) + sorted((results_dir / "multi").glob("*.json"))
    if legacy:
        return legacy
    return sorted((results_dir / "asset").glob("*.json"))


def single_asset_files(results_dir: Path) -> List[Path]:
    """单文本资产的唯一实现：``single/*.json``，缺失时回落 ``asset/*.json``。

    vault 这类"只投影单书、不合并多书论点"的消费者必须用它，
    不能借用 ``asset_files``（那会把 multi/ 也算进来，导致论点重复）。
    """
    singles = sorted((results_dir / "single").glob("*.json"))
    if singles:
        return singles
    return sorted((results_dir / "asset").glob("*.json"))


def discover_sources(results_dir: Path) -> Dict[str, Path]:
    """Return {source_id: extracted/<dir>} for every manifest under results_dir."""
    sources: Dict[str, Path] = {}
    for manifest in sorted((results_dir / "extracted").glob("*/manifest.json")):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        source_id = data.get("source_id")
        if isinstance(source_id, str) and source_id:
            sources[source_id] = manifest.parent
    return sources


def source_dir(results_dir: Path, source_id: str) -> Path | None:
    """Resolve one source_id, with a lenient fallback for legacy directory names."""
    sources = discover_sources(results_dir)
    if source_id in sources:
        return sources[source_id]
    candidate = results_dir / "extracted" / source_id
    return candidate if candidate.is_dir() else None


def source_content_paths(results_dir: Path) -> Dict[str, Path]:
    """{source_id: content.md}，只收录 manifest 与正文层都在的来源。"""
    mapping: Dict[str, Path] = {}
    for source_id, directory in discover_sources(results_dir).items():
        content = directory / "content.md"
        if content.is_file():
            mapping[source_id] = content
    return mapping


def portable_path(path: Path, results_dir: Path) -> str:
    """Render a path relative to results_dir when possible, else keep its name."""
    try:
        return path.resolve().relative_to(results_dir.resolve()).as_posix()
    except ValueError:
        return path.name


def relative_source_dir(results_dir: Path, source_id: str) -> str:
    path = source_dir(results_dir, source_id)
    if path is None:
        return f"extracted/{source_id}"
    return path.relative_to(results_dir).as_posix()


def resolve_results_path(raw: str, results_dir: Path) -> Path:
    """把记录里的相对路径解析成绝对路径，**只依据 results_dir，不依据 cwd**。

    支持两种既有写法：
    - results-dir 相对：`single/01-xxx.json`；
    - 仓库相对：`project/investing/single/01-xxx.json`——按 results_dir 的尾部
      路径前缀剥离后再拼接，因此在任何 cwd 下结论都一样。

    找不到时返回 `results_dir / raw`（不回落 cwd），由调用方报"文件不存在"，
    避免"换个目录跑就悄悄指向另一份文件"。
    """
    path = Path(str(raw))
    if path.is_absolute():
        return path
    direct = results_dir / path
    if direct.exists():
        return direct
    parts = path.parts
    tail = results_dir.parts
    for size in range(min(len(parts), len(tail)), 0, -1):
        if parts[:size] == tail[-size:]:
            candidate = results_dir.joinpath(*parts[size:])
            if candidate.exists():
                return candidate
    return direct
