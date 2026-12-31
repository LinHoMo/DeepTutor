"""能力包投影适配器。

复用 toolchain 的能力包渲染器与门禁（``capabilities.json`` 绑定资产哈希）。
产物落进 ``projections/pack/``。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from funnelread.projects.personal import PersonalProject
from funnelread.projections._bridge import TOOLCHAIN, run_renderer

RENDERER = TOOLCHAIN / "export" / "build_pack.py"
CHECKER = TOOLCHAIN / "export" / "check_pack.py"


def render_pack(project: PersonalProject, source_id: str = "*", *,
                out: Optional[Path] = None, check: bool = True) -> Dict:
    """把项目资产投影为可装载能力包。

    ``capabilities.json`` 是能力包的唯一真源；缺省时由资产的 ``action_guide``
    确定性生成（不新增主张，只把已有行动步骤转成卡片）。
    """
    pack_dir = Path(out) if out else project.projections_dir() / "pack"
    pack_dir.mkdir(parents=True, exist_ok=True)
    legacy = project.root.parent.parent / "packs" / project.root.name
    if project.root.parent.name == "project" and any(legacy.glob("S[0-9][0-9][0-9]/capabilities.json")):
        # Keep the category name used by build_pack and its index checker.
        # Only copy the pack inputs. The renderer writes to projections, never to the originals.
        pack_dir = pack_dir / legacy.name
        inputs = [legacy / "boundaries.json", legacy / "trigger-prompts.json"]
        inputs.extend(legacy.glob("S[0-9][0-9][0-9]/capabilities.json"))
        for path in inputs:
            if path.is_file():
                target = pack_dir / path.relative_to(legacy)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        seeded = 0
    else:
        seeded = _seed_capabilities(project, pack_dir)
    if not any(pack_dir.glob("*/capabilities.json")):
        # 能力包只收可执行动作：资产没有 action_guide 时没有可装的东西，
        # 诚实跳过而不是渲染一个空包或报错。
        return {"path": str(pack_dir), "files": 0, "seeded": 0, "skipped": "no action_guide",
                "reason": "资产未产出可执行动作，能力包为空；先补 action_guide 再投影。"}
    proc = run_renderer(RENDERER, ["--packs-dir", str(pack_dir), "--results-dir", str(project.root)])
    if proc.returncode != 0:
        raise RuntimeError(f"pack projection failed: {proc.stderr or proc.stdout}")
    result = {"path": str(pack_dir), "renderer": str(RENDERER), "seeded": seeded}
    if check:
        checked = run_renderer(CHECKER, ["--packs-dir", str(pack_dir), "--results-dir", str(project.root)])
        result["check_ok"] = checked.returncode == 0
        if checked.returncode != 0:
            raise RuntimeError(f"pack gate failed: {checked.stderr or checked.stdout}")
    files = 0
    for path in sorted(p for p in pack_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(pack_dir).as_posix()
        oid = project.store.put_bytes(path.read_bytes())
        project.store.link(source_id, f"pack/{rel}", oid, meta={"format": "capability-pack"})
        files += 1
    result["files"] = files
    return result


def _seed_capabilities(project: PersonalProject, pack_dir: Path) -> int:
    """缺 ``capabilities.json`` 时，由资产的 action_guide 确定性生成真源。

    只搬运已有行动步骤，不新增主张；已有真源一律不覆盖（人写过就听人的）。
    """
    import json

    from funnelread.core.store import sha256_file

    seeded = 0
    for asset_path in sorted((project.root / "asset").glob("*.json")):
        asset = json.loads(asset_path.read_text(encoding="utf-8"))
        meta = asset.get("metadata", {})
        source_ids = meta.get("source_ids") or []
        if not source_ids:
            continue
        sid = source_ids[0]
        book_dir = pack_dir / sid
        target = book_dir / "capabilities.json"
        if target.exists():
            continue
        cards = []
        argument_ids = [a.get("argument_id") for a in asset.get("core_arguments", []) if a.get("argument_id")]
        for index, step in enumerate(asset.get("action_guide", []), start=1):
            action = (step.get("action") or "").strip()
            if not action:
                continue
            refs = list(step.get("source_refs", []))
            # 能力卡必须绑定论点，且证据锚点 ≥2 条（check_pack 门禁）
            if len(refs) < 2:
                continue
            cards.append({
                "id": f"{sid}-C{index:02d}",
                "name": action[:24],
                "trigger": [action],
                # 不触发条件必须显式写出，否则不许立卡（与 check_pack 门禁一致）
                "do_not_trigger": ["原文没有给出该步骤时", "只想看全书摘要而非操作时"],
                "procedure": [action],
                "prerequisites": list(step.get("prerequisites", [])),
                "boundaries": [],
                "failure_modes": [],
                "evidence_refs": refs,
                "argument_ids": argument_ids[:1],
                "related": [],
            })
        if not cards:
            continue
        book_dir.mkdir(parents=True, exist_ok=True)
        covered = {aid for card in cards for aid in card.get("argument_ids", [])}
        uncarded = [aid for aid in argument_ids if aid not in covered]
        target.write_text(json.dumps({
            "schema_version": "1.0",
            "source_id": sid,
            "title": meta.get("title", sid),
            "category": pack_dir.name,
            "asset": asset_path.relative_to(project.root).as_posix(),
            "asset_version": meta.get("asset_version", "unknown"),
            "asset_sha256": sha256_file(asset_path),
            "coverage_policy": "能力卡只收可执行动作；其余论点逐条列在 coverage.not_carded。",
            "coverage": {"not_carded": [{"argument_id": aid,
                                        "reason": "该论点不是可执行动作，按 coverage_policy 不立卡"}
                                       for aid in uncarded]},
            "one_line": asset.get("core_topic", {}).get("conclusion", "")[:80],
            "when_to_read": [],
            "when_not_to_read": [],
            "cards": cards,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        seeded += 1
    return seeded
