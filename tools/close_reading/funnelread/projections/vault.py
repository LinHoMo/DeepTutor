"""Obsidian vault 投影适配器。

复用 toolchain 的 vault 渲染器（原子笔记、块锚点、Dataview、图谱配置）。
产物落进 ``projections/vault/``；个人层由渲染器按 no-overwrite 策略处理，
本适配器不碰用户内容。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from funnelread.projects.personal import PersonalProject
from funnelread.projections._bridge import (
    TOOLCHAIN,
    asset_hash,
    register_tree,
    run_renderer,
)

RENDERER = TOOLCHAIN / "render_vault.py"
CHECKER = TOOLCHAIN / "check_vault.py"


def render_vault(project: PersonalProject, source_id: str = "*", *,
                 out: Optional[Path] = None, check: bool = True) -> Dict:
    """把项目资产投影为 Obsidian vault。

    ``source_id`` 仅作 Store 登记分组用（vault 是项目级产物，渲染器读全部资产）。
    ``check=True`` 时随后跑 vault 门禁；不通过即报错，不留半成品。
    """
    vault_dir = Path(out) if out else project.projections_dir() / "vault"
    vault_dir.parent.mkdir(parents=True, exist_ok=True)
    proc = run_renderer(RENDERER, ["--results-dir", str(project.root), "--out", str(vault_dir)])
    if proc.returncode != 0:
        raise RuntimeError(f"vault projection failed: {proc.stderr or proc.stdout}")
    result = {"path": str(vault_dir), "renderer": str(RENDERER)}
    if check:
        checked = run_renderer(CHECKER, ["--results-dir", str(project.root), "--vault-dir", str(vault_dir)])
        result["check_ok"] = checked.returncode == 0
        if checked.returncode != 0:
            raise RuntimeError(f"vault gate failed: {checked.stderr or checked.stdout}")
    # 个人层不登记进 Store（用户自有内容，不由投影重建）
    personal = project.mine_dir()
    files = 0
    for path in sorted(p for p in vault_dir.rglob("*") if p.is_file()):
        if personal in path.parents or path.is_relative_to(personal):
            continue
        rel = path.relative_to(vault_dir).as_posix()
        oid = project.store.put_bytes(path.read_bytes())
        project.store.link(source_id, f"vault/{rel}", oid, meta={"format": "vault-3"})
        files += 1
    result["files"] = files
    return result
