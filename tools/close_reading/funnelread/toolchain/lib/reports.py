"""报告写入的统一入口：当前视图 + 带时间戳的历史副本。

背景：质量报告默认直接覆盖，`--dry-run` 复跑一次就能把上一轮的修正清单清零，
审计轨迹随之消失（本项目确实发生过）。这里把"当前视图"和"历史"分开：
当前文件仍是 `quality/<name>.json`，历史落在 `quality/history/<name>-<时间>.json`。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List


def write_json(path: Path, data: Any, history: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"

    previous = None
    if path.exists():
        try:
            previous = path.read_text(encoding="utf-8")
        except OSError:
            previous = None

    path.write_text(payload, encoding="utf-8")
    if history and previous != payload:
        archive_dir = path.parent / "history"
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = archive_dir / f"{path.stem}-{stamp}.json"
        if target.exists():
            target = archive_dir / f"{path.stem}-{stamp}-{len(list(archive_dir.glob(path.stem + '-*.json')))}.json"
        target.write_text(payload, encoding="utf-8")
    return path


def snapshot(directory: Path, label: str) -> Path:
    """把目录下现有 *.json 整体快照一份，用于"跑检查前"的状态留存。"""
    directory = Path(directory)
    archive_dir = directory / "history" / label
    archive_dir.mkdir(parents=True, exist_ok=True)
    copied: List[str] = []
    for source in sorted(directory.glob("*.json")):
        (archive_dir / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        copied.append(source.name)
    return archive_dir


def history_labels(directory: Path) -> List[str]:
    history = Path(directory) / "history"
    if not history.is_dir():
        return []
    return sorted(item.name for item in history.iterdir() if item.is_dir())


def prune_history(directory: Path, keep: int) -> List[str]:
    """只保留最近 keep 份历史，避免 quality/history 无上限增长。

    两类历史都裁：跑检查前的整体快照 `history/pre-<UTC>/`，以及单份报告的
    `history/<name>-<UTC>.json`。release 目录里的不可变质量快照不在这里，
    不受影响（check_best_pointer 校验的是那一份）。
    """
    if keep < 1:
        return []
    history = Path(directory) / "history"
    if not history.is_dir():
        return []
    removed: List[str] = []
    snapshots = sorted((item for item in history.iterdir() if item.is_dir()), key=lambda p: p.name)
    for item in snapshots[:-keep] if len(snapshots) > keep else []:
        for child in sorted(item.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        item.rmdir()
        removed.append(str(item))
    groups: dict[str, List[Path]] = {}
    for item in sorted(history.glob("*.json")):
        # 名字形如 <stem>-<UTC>.json，同秒重复时再追加 -<序号>；按 stem 分组，
        # 不能按最后一个连字符切（会把同秒的副本拆成多组，裁剪不干净）。
        match = re.match(r"^(?P<stem>.+?)-\d{8}T\d{6}Z", item.name)
        stem = match.group("stem") if match else item.stem
        groups.setdefault(stem, []).append(item)
    for files in groups.values():
        files.sort(key=lambda p: p.name)
        if len(files) > keep:
            for item in files[:-keep]:
                item.unlink()
                removed.append(str(item))
    return removed
