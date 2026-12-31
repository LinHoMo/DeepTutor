"""report-v1 投影适配器。

复用 toolchain 的 report-v1 渲染器（frontmatter 哈希绑定、论点 ID、隐藏 refs 行），
产物落进 ``projections/<sid>/``，并在 Store 登记指针。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from funnelread.core.store import sha256_file
from funnelread.projects.personal import PersonalProject
from funnelread.projections._bridge import (
    TOOLCHAIN,
    asset_hash,
    register_tree,
    require_asset,
    run_renderer,
)

RENDERER = TOOLCHAIN / "render_report.py"


def render_report_v1(project: PersonalProject, source_id: str, *,
                     renderer: Optional[Path] = None) -> Dict:
    """把 asset JSON 投影为 report-v1 Markdown。渲染器缺失即报错，不手写 Markdown。"""
    asset_path = require_asset(project, source_id)
    out_dir = project.projections_dir() / source_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "report.md"
    proc = run_renderer(Path(renderer) if renderer else RENDERER,
                        ["--asset", str(asset_path), "--out", str(out_path)])
    if proc.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"report-v1 projection failed: {proc.stderr or proc.stdout}")
    digest = sha256_file(out_path)
    oid = project.store.put_bytes(out_path.read_bytes())
    project.store.link(source_id, "report.md", oid,
                       meta={"asset_sha256": asset_hash(project, source_id), "format": "report-v1"})
    return {"path": str(out_path), "sha256": digest, "object_id": oid,
            "renderer": str(RENDERER)}
