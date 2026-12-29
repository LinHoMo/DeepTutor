#!/usr/bin/env python3
"""0.11.0 修订工作流：以已有 JSON 资产为底，按补丁生成新版本，不覆盖原文件。

设计原则：
- 读 base JSON + `parents.jsonl`，只允许在 `--allow-chapters` 范围内补证据；
- 顶层 `source_refs` 自动归一为“顶层 + evidence”并集，修 0.10.x 的 A11 类问题；
- 置信度只给 `confidence_suggestion`，不自动改写，必须由人确认；
- 输出 `asset.json`、`revision.json`、`diff.md`，默认拒绝覆盖已有文件。

补丁格式见 `references/revision-patch.md`。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import iter_arguments, ref_chapter  # noqa: E402

REF_RE = re.compile(r"^(S\d{3})#([A-Za-z0-9.\-]+)$")
DB_KEYS = {
    "append_arguments": ("core_arguments", "argument_id"),
    "append_themes": ("theme_tree", "theme"),
    "append_concepts": ("key_concepts", "term"),
    "append_actions": ("action_guide", "step"),
    "append_limitations": ("limitations", "issue"),
}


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

def collect_refs(value: Any) -> List[str]:
    refs: List[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"source_refs", "basis_refs"} and isinstance(child, list):
                for ref in child:
                    if isinstance(ref, str) and ref not in refs:
                        refs.append(ref)
            else:
                for ref in collect_refs(child):
                    if ref not in refs:
                        refs.append(ref)
    elif isinstance(value, list):
        for child in value:
            for ref in collect_refs(child):
                if ref not in refs:
                    refs.append(ref)
    return refs


def normalize_argument(argument: Dict[str, Any]) -> List[str]:
    """顶层 refs 补齐 evidence 里的锚点；返回补齐的锚点。"""
    top = [ref for ref in argument.get("source_refs") or [] if isinstance(ref, str)]
    evidence: List[str] = []
    for item in argument.get("evidence") or []:
        for ref in item.get("source_refs") or []:
            if isinstance(ref, str) and ref not in evidence:
                evidence.append(ref)
    missing = [ref for ref in evidence if ref not in top]
    if missing:
        argument["source_refs"] = top + missing
    return missing


def ref_chapter_numbers(refs: Iterable[str]) -> Set[str]:
    return {chapter for ref in refs if (chapter := ref_chapter(ref))}


def load_patch(path: Path) -> Dict[str, Any]:
    patch = read_json(path)
    if not isinstance(patch, dict):
        raise ValueError("补丁必须是 JSON 对象")
    return patch


def load_parent_refs(path: Optional[Path]) -> Set[str]:
    refs: Set[str] = set()
    if not path:
        return refs
    if not path.is_file():
        raise ValueError(f"parents.jsonl 不存在：{path}")
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        for ref in row.get("source_refs") or []:
            if isinstance(ref, str) and ref.startswith("S") and "#C" in ref:
                refs.add(ref)
    return refs


def apply_patch(base: Dict[str, Any], patch: Dict[str, Any], allow_chapters: Set[str]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    documents_all = result.get("documents") if result.get("mode") == "multi" else [result]
    if not isinstance(documents_all, list):
        documents_all = [result]
    target_source = str(patch.get("source_id") or "")
    if result.get("mode") == "multi" and target_source:
        documents = [doc for doc in documents_all if str(doc.get("source_id")) == target_source]
        if not documents:
            raise ValueError(f"多书补丁找不到 source_id={target_source}")
    else:
        documents = documents_all
    if result.get("mode") == "multi" and not target_source and any(key in patch for key in DB_KEYS):
        raise ValueError("多书补丁涉及 append_*，必须给 source_id")

    metadata_update = patch.get("metadata") or {}
    if isinstance(metadata_update, dict):
        for document in documents:
            document.setdefault("metadata", {}).update(copy.deepcopy(metadata_update))
    for key in ("asset_version", "supersedes", "change_summary", "revision_reason"):
        if key in patch:
            for document in documents:
                document.setdefault("metadata", {})[key] = patch[key]

    allowed_refs: List[str] = []
    for key, (target, id_field) in DB_KEYS.items():
        items = patch.get(key) or []
        if not isinstance(items, list):
            raise ValueError(f"{key} 必须是数组")
        if not items:
            continue
        for document in documents:
            existing = document.get(target) or []
            existing_ids = {str(item.get(id_field)) for item in existing if isinstance(item, dict)}
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError(f"{key} 的每一项必须是对象")
                item = copy.deepcopy(item)
                item_id = str(item.get(id_field))
                if item_id in existing_ids:
                    raise ValueError(f"{key} 中 {id_field}={item_id} 已存在；更新请用 update_*")
                allowed_refs.extend(collect_refs(item))
                existing.append(item)
                existing_ids.add(item_id)
            document[target] = existing

    for update in patch.get("update_arguments") or []:
        if not isinstance(update, dict):
            raise ValueError("update_arguments 的每一项必须是对象")
        argument_id = str(update.get("argument_id") or "")
        changes = update.get("set") or {}
        if not argument_id or not isinstance(changes, dict):
            raise ValueError("update_arguments 需要 argument_id 和 set 对象")
        found = False
        for document in documents:
            for argument in document.get("core_arguments") or []:
                if str(argument.get("argument_id")) == argument_id:
                    argument.update(copy.deepcopy(changes))
                    allowed_refs.extend(collect_refs(changes))
                    found = True
                    break
            if found:
                break
        if not found:
            raise ValueError(f"update_arguments 找不到 {argument_id}")

    # 主题的 argument_ids 更新
    for update in patch.get("update_themes") or []:
        if not isinstance(update, dict):
            raise ValueError("update_themes 的每一项必须是对象")
        theme_name = str(update.get("theme") or "")
        changes = update.get("set") or {}
        if not theme_name or not isinstance(changes, dict):
            raise ValueError("update_themes 需要 theme 和 set 对象")
        found = False
        for document in documents:
            for theme in document.get("theme_tree") or []:
                if str(theme.get("theme")) == theme_name:
                    theme.update(copy.deepcopy(changes))
                    allowed_refs.extend(collect_refs(changes))
                    found = True
                    break
            if found:
                break
        if not found:
            raise ValueError(f"update_themes 找不到 {theme_name}")

    if allow_chapters:
        bad = sorted(chapter for chapter in ref_chapter_numbers(allowed_refs) if chapter not in allow_chapters)
        if bad:
            raise ValueError(f"补丁引用了未授权章节：{', '.join(bad)}；允许：{', '.join(sorted(allow_chapters))}")

    normalized = []
    for document in documents:
        for argument in document.get("core_arguments") or []:
            missing = normalize_argument(argument)
            if missing:
                normalized.append({"argument_id": argument.get("argument_id"), "added": missing})
    result["_revision_normalized"] = normalized
    result["_revision_refs"] = allowed_refs
    return result


def confidence_suggestions(asset: Dict[str, Any]) -> List[Dict[str, Any]]:
    suggestions = []
    for argument in iter_arguments(asset):
        chapters = ref_chapter_numbers(argument.get("source_refs") or [])
        if not argument.get("source_refs"):
            candidate = "低"
        elif len(chapters) >= 2:
            candidate = "高"
        else:
            candidate = "中"
        current = argument.get("confidence")
        if current != candidate:
            suggestions.append(
                {
                    "argument_id": argument.get("argument_id"),
                    "current": current,
                    "suggested": candidate,
                    "chapters": sorted(chapters),
                    "note": "只给建议，不自动改写；请人工确认后再 update_arguments。",
                }
            )
    return suggestions


def diff_markdown(base: Dict[str, Any], revised: Dict[str, Any], patch: Dict[str, Any], suggestions: List[Dict[str, Any]]) -> str:
    lines = ["# 资产修订 diff", ""]
    lines.append(f"- 补丁：`{patch.get('patch_id', '未命名')}`")
    lines.append(f"- 版本：`{base.get('metadata', {}).get('asset_version', '?')}` → `{revised.get('metadata', {}).get('asset_version', '?')}`")
    lines.append("")
    base_args = {str(arg.get("argument_id")): arg for arg in iter_arguments(base)}
    new_args = {str(arg.get("argument_id")): arg for arg in iter_arguments(revised)}
    added = sorted(set(new_args) - set(base_args))
    if added:
        lines.append("## 新增论点")
        for argument_id in added:
            arg = new_args[argument_id]
            lines.append(f"- **{argument_id}**：{arg.get('argument')}")
            lines.append(f"  - 引用：{', '.join(arg.get('source_refs') or [])}")
        lines.append("")
    changed = []
    for argument_id in sorted(set(base_args) & set(new_args)):
        old = base_args[argument_id]
        new = new_args[argument_id]
        fields = [key for key in ("argument", "confidence", "confidence_basis", "source_refs") if old.get(key) != new.get(key)]
        if fields:
            changed.append((argument_id, fields, old, new))
    if changed:
        lines.append("## 修改论点")
        for argument_id, fields, old, new in changed:
            lines.append(f"- **{argument_id}**：修改 {', '.join(fields)}")
            if "argument" in fields:
                lines.append(f"  - 旧：{old.get('argument')}")
                lines.append(f"  - 新：{new.get('argument')}")
            if "source_refs" in fields:
                lines.append(f"  - 引用：{len(old.get('source_refs') or [])} → {len(new.get('source_refs') or [])}")
        lines.append("")
    if suggestions:
        lines.append("## 置信度复核建议")
        lines.append("| 论点 | 当前 | 建议 | 覆盖章节 |")
        lines.append("|---|---|---|---|")
        for item in suggestions:
            lines.append(f"| {item['argument_id']} | {item['current']} | {item['suggested']} | {', '.join(item['chapters'])} |")
        lines.append("")
    lines.append("## 未自动做的事")
    lines.append("- 没有自动改写置信度；请在补丁中显式 `update_arguments`。")
    lines.append("- 没有自动重写 Markdown；请用修订后的 JSON 重新生成或人工同步，并跑 `check_report_consistency.py`。")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--patch", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--allow-chapters", default="", help="逗号分隔的章节号，如 C022,C023；空表示不限制")
    parser.add_argument("--parents", type=Path, default=None, help="对应 source 的 parents.jsonl；提供后校验新锚点真实存在")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="允许覆盖 out-dir 中已有 asset.json")
    parser.add_argument("--validate", action="store_true", help="写完后调用 validate_output.py")
    args = parser.parse_args()

    base = read_json(args.base)
    patch = load_patch(args.patch)
    allow = {item.strip().upper() for item in args.allow_chapters.split(",") if item.strip()}
    try:
        revised = apply_patch(base, patch, allow)
        patch_refs = revised.pop("_revision_refs", [])
        if args.parents:
            parent_refs = load_parent_refs(args.parents)
            missing = sorted(ref for ref in patch_refs if "#C" in ref and ref not in parent_refs)
            if missing:
                raise ValueError(f"补丁引用在 parents.jsonl 中不存在：{', '.join(missing[:10])}")
    except ValueError as exc:
        print(f"revise_asset: 补丁错误：{exc}", file=sys.stderr)
        return 2
    suggestions = confidence_suggestions(revised)
    normalized = revised.pop("_revision_normalized", [])

    output_asset = args.out_dir / "asset.json"
    revision_path = args.out_dir / "revision.json"
    diff_path = args.out_dir / "diff.md"
    if not args.dry_run:
        if output_asset.exists() and not args.force:
            print(f"revise_asset: 输出已存在，拒绝覆盖：{output_asset}（用 --force 明确覆盖）", file=sys.stderr)
            return 1
        args.out_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(revised, ensure_ascii=False, indent=2) + "\n"
        if args.validate:
            # 先校验再落盘：校验失败时不得把无效资产留在磁盘上（否则下次运行
            # 还会因"输出已存在"被拒绝，人被迫手工清理）。
            validator = Path(__file__).resolve().parents[3] / "funnelread" / "toolchain" / "core" / "validate_output.py"
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False, encoding="utf-8", newline="\n"
            ) as handle:
                handle.write(payload)
                probe = Path(handle.name)
            try:
                result = subprocess.run(
                    [sys.executable, str(validator), str(probe)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                )
                print((result.stdout or "").strip())
                if result.returncode != 0:
                    print((result.stderr or "").strip(), file=sys.stderr)
                    print("revise_asset: 校验未通过，未写任何文件", file=sys.stderr)
                    return result.returncode
            finally:
                probe.unlink(missing_ok=True)
        temp_asset = output_asset.with_suffix(".json.tmp")
        temp_asset.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(temp_asset, output_asset)
        revision = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "base": {"file": str(args.base), "sha256": sha256(args.base)},
            "patch": {"file": str(args.patch), "sha256": sha256(args.patch)},
            "output": {"file": str(output_asset), "sha256": sha256(output_asset)},
            "asset_version": revised.get("metadata", {}).get("asset_version"),
            "normalized_refs": normalized,
            "confidence_suggestions": suggestions,
            "allow_chapters": sorted(allow),
        }
        revision_path.write_text(
            json.dumps(revision, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        diff_path.write_text(diff_markdown(base, revised, patch, suggestions), encoding="utf-8", newline="\n")
        print(f"revise_asset: -> {output_asset} ({sha256(output_asset)[:12]}…)")
        print(f"revise_asset: -> {revision_path}")
        print(f"revise_asset: -> {diff_path}")
    else:
        print(f"revise_asset: dry-run，不写文件；论点 {len(list(iter_arguments(revised)))}，置信度建议 {len(suggestions)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
