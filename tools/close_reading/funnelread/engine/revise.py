"""修订闭环：人写补丁 → 应用 → 重投影 → 门禁 → 发布。

把 0.x 里分散的 ``revise_asset.py`` + ``render_report.py`` + ``finalize_release.py``
串成一条命令。默认**不发布**，只在门禁通过后提示下一步；``--release`` 才发版。

补丁格式（与 ``references/revision-patch.md`` 一致）::

    {
      "source_id": "S001",
      "update_arguments": [
        {"argument_id": "S001-A01", "argument": "...", "source_refs": ["S001#C001-P0001"]}
      ],
      "add_arguments": [ ... ],
      "reason": "为什么改"
    }
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Dict, Optional

from funnelread.engine.session import ProjectLike, ReadingSession


class ReviseError(RuntimeError):
    """补丁无法应用或修订后未过门禁。"""


def _verify_anchors(asset: Dict, anchors) -> None:
    """补丁里的新锚点必须真实存在，且顶层 source_refs 必须落在 evidence 并集内。

    门禁只看 evidence 的并集，所以"只改 source_refs"能骗过它；
    修订必须自己先挡住这种伪造。
    """
    from funnelread.core.refs import iter_refs

    problems = []
    for path, ref in iter_refs(asset):
        if not anchors.exists(ref):
            problems.append(f"{path}: 锚点不存在 {ref}")
    for index, argument in enumerate(asset.get("core_arguments", [])):
        declared = set(argument.get("source_refs") or [])
        union = {r for ev in argument.get("evidence", []) for r in ev.get("source_refs", [])}
        outside = declared - union
        if outside:
            problems.append(
                f"core_arguments[{index}].source_refs 不在 evidence 并集中: {sorted(outside)}"
            )
    if problems:
        raise ReviseError("补丁锚点校验失败：" + "；".join(problems[:5]))


def apply_patch(project: ProjectLike, source_id: str, patch_path: str | Path,
                *, session: ReadingSession, profile: str = "standard",
                release: bool = False) -> Dict:
    """应用补丁并走完校验链。返回结构化结果。"""
    patch = json.loads(Path(patch_path).read_text(encoding="utf-8"))
    asset_path = project.asset_path(source_id)
    if not asset_path.exists():
        raise ReviseError(f"资产不存在，无法修订: {asset_path}")
    asset = json.loads(asset_path.read_text(encoding="utf-8"))
    before_sha = _sha(asset_path)

    changed = _apply(asset, patch, source_id)
    if not changed:
        return {"changed": False, "reason": "补丁未改动任何字段", "asset": str(asset_path)}

    from funnelread.core.refs import AnchorIndex

    anchors = AnchorIndex.from_extract_dir(project.extracted_dir(source_id))
    _verify_anchors(asset, anchors)

    # 先写临时副本，过门禁后才落盘——避免半成品污染真源
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "asset.json"
        candidate.write_text(json.dumps(asset, ensure_ascii=False, indent=2), encoding="utf-8")
        staged = project.asset_path(source_id)
        original_bytes = staged.read_bytes()
        try:
            staged.write_bytes(candidate.read_bytes())
            reports = session.gate(profile, asset=asset)
        except Exception:
            staged.write_bytes(original_bytes)  # 回滚
            raise
        if not all(r.ok for r in reports):
            staged.write_bytes(original_bytes)
            failed = [(r.name, r.violations[:3]) for r in reports if not r.ok]
            raise ReviseError(f"修订后门禁未通过，已回滚：{failed}")

    result = {
        "changed": True,
        "asset": str(asset_path),
        "before_sha256": before_sha,
        "after_sha256": _sha(asset_path),
        "gates_ok": True,
        "profile": profile,
        "released": False,
    }
    if release:
        record = session.release()
        result["released"] = True
        result["release"] = record.get("version")
    return result


def _apply(asset: Dict, patch: Dict, source_id: str) -> bool:
    """把补丁应用到资产 dict，返回是否真的改了东西。"""
    changed = False
    arguments = asset.setdefault("core_arguments", [])
    by_id = {a.get("argument_id"): a for a in arguments if a.get("argument_id")}

    for item in patch.get("update_arguments", []) or []:
        aid = item.get("argument_id")
        target = by_id.get(aid)
        if target is None:
            raise ReviseError(f"补丁引用了不存在的论点: {aid}")
        for key in ("argument", "source_refs", "basis_refs", "statement_type",
                    "confidence", "confidence_basis", "section_path", "display",
                    "evidence"):
            if key in item:
                target[key] = item[key]
                changed = True
        # 只改 source_refs 而不动 evidence，等于让顶层引用脱离证据支撑；
        # 校验阶段会拦下（_verify_anchors 要求 source_refs ⊆ evidence 并集）。

    for item in patch.get("add_arguments", []) or []:
        aid = item.get("argument_id")
        if not aid:
            raise ReviseError("add_arguments 每项必须带 argument_id")
        if aid in by_id:
            raise ReviseError(f"论点已存在，请用 update_arguments: {aid}")
        arguments.append(item)
        by_id[aid] = item
        changed = True

    if "metadata" in patch:
        for key, value in patch["metadata"].items():
            asset.setdefault("metadata", {})[key] = value
            changed = True

    if changed:
        asset.setdefault("metadata", {})["revision_reason"] = patch.get("reason", "")
    return changed


def _sha(path: Path) -> str:
    from funnelread.core.store import sha256_file

    return sha256_file(path)
