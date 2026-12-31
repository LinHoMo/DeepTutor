"""投影桥接：调用 toolchain 渲染器的唯一实现。

三个投影适配器（report-v1 / vault / pack）共用这一份子进程调用、编码处理与
Store 登记逻辑——适配器之间不重复。Phase D 把渲染器改为库函数直调时，
只改本模块，适配器签名不变。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from funnelread.core.store import sha256_file
from funnelread.projects.personal import PersonalProject

PACKAGE = Path(__file__).resolve().parents[1]
TOOLCHAIN = PACKAGE / "toolchain"


def run_renderer(script: Path, args: Sequence[str], *, timeout: int = 900) -> subprocess.CompletedProcess:
    """调用一个 toolchain 渲染器。统一 UTF-8 编码（中文 Windows 必需）。"""
    if not script.exists():
        raise FileNotFoundError(f"renderer not found: {script}")
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=timeout,
    )


def register_tree(project: PersonalProject, source_id: str, name: str, root: Path,
                  *, asset_sha256: str, fmt: str) -> Dict:
    """把一棵投影产物树登记进 Store（每个文件一个指针，同字节只存一份）。"""
    files: List[str] = []
    if root.is_file():
        candidates = [root]
    else:
        candidates = sorted(p for p in root.rglob("*") if p.is_file())
    for path in candidates:
        rel = path.relative_to(root).as_posix() if root.is_dir() else path.name
        oid = project.store.put_bytes(path.read_bytes())
        project.store.link(source_id, f"{name}/{rel}", oid,
                           meta={"asset_sha256": asset_sha256, "format": fmt})
        files.append(rel)
    return {"files": len(files), "tree": str(root)}


def asset_hash(project: PersonalProject, source_id: str) -> str:
    return sha256_file(project.asset_path(source_id))


def require_asset(project: PersonalProject, source_id: str) -> Path:
    path = project.asset_path(source_id)
    if not path.exists():
        raise FileNotFoundError(f"asset not assembled yet: {path}")
    return path
