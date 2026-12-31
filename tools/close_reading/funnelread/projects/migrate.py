"""把 0.x 类别目录收编为个人项目（additive，零字节改动）。

设计约束（来自数据契约审计）：
- release 链绑定资产/投影/质量快照的哈希，**改一个字节就断链**；
- S002 的正文层是不可复现的一次性冻结产物，删了无法重建；
- `个人层/` 是用户自有内容，vault 的 wikilink 依赖其现有位置。

因此收编是**只加不动**：
1. 写 `project.json`（身份、来源登记、范围、状态）；
2. 个人层命名空间映射到既有 `obsidian/个人层/`（不复制、不搬迁）；
3. 既有 `sources/ extracted/ single/ multi/ quality/ reanalysis/ obsidian/`
   全部原样保留——它们同时仍是合法的 0.x results-dir，toolchain 门禁照常可跑。

前后对全部既有文件做 SHA-256 快照比对；任何一个字节变化即报错回滚身份层。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from funnelread.core.store import sha256_file
from funnelread.projects.personal import PersonalProject, ProjectManifest, slugify

# 收编时绝不触碰的既有子树
PRESERVED = ("sources", "extracted", "single", "multi", "quality", "reanalysis", "obsidian", "briefs")


def _snapshot(root: Path) -> Dict[str, str]:
    """既有文件的路径→哈希快照（跳过身份层与缓存）。"""
    snapshot: Dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel in ("project.json",) or rel.startswith((".funnelread/", "mine/")):
            continue
        if "__pycache__" in rel or ".cache" in rel:
            continue
        snapshot[rel] = sha256_file(path)
    return snapshot


def _discover_sources(root: Path) -> List[Dict]:
    """从提取层 manifest 与 sources/index.json 登记来源。"""
    records: List[Dict] = []
    index_path = root / "sources" / "index.json"
    index: Dict = {}
    if index_path.exists():
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            index = {}
    extracted = root / "extracted"
    if not extracted.exists():
        return records
    for candidate in sorted(extracted.iterdir()):
        manifest_path = candidate / "manifest.json"
        if not manifest_path.is_file():
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        sid = manifest.get("source_id")
        if not sid:
            continue
        records.append({
            "source_id": sid,
            "title": manifest.get("title", sid),
            "extracted_dir": candidate.name,
            "manifest_sha256": sha256_file(manifest_path),
            "source_sha256": manifest.get("source_sha256", ""),
            "backend": manifest.get("extraction", {}).get("backend", ""),
            "reproducible": manifest.get("extraction", {}).get("reproducible", True),
            "chapters": manifest.get("statistics", {}).get("chapter_count", 0),
        })
    return records


def adopt_category(root: str | Path, *, title: Optional[str] = None,
                   scope: str = "full", tags: Optional[List[str]] = None,
                   dry_run: bool = False) -> Dict:
    """把一个 0.x 类别目录收编为个人项目。返回迁移报告。"""
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(root)
    if (root / "project.json").exists():
        raise FileExistsError(f"already adopted: {root / 'project.json'}")

    before = _snapshot(root)
    sources = _discover_sources(root)
    name = title or root.name
    manifest = ProjectManifest(
        title=name,
        slug=slugify(name),
        project_id=f"p-{slugify(name)[:24]}-{datetime.now(timezone.utc).strftime('%Y%m%d')}",
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        sources=sources,
        scope=scope,
        tags=list(tags or [root.name]),
        status="read" if (root / "single").exists() and any((root / "single").glob("*.json")) else "inbox",
        arch_version=__import__("funnelread").ARCH_VERSION,
    )
    report = {
        "root": str(root),
        "title": name,
        "sources": [s["source_id"] for s in sources],
        "files_before": len(before),
        "dry_run": dry_run,
        "personal_layer": "",
        "preserved_subtrees": [d for d in PRESERVED if (root / d).exists()],
    }
    if dry_run:
        report["would_create"] = ["project.json"]
        return report

    manifest.save(root / "project.json")
    project = PersonalProject(root, manifest)
    project._seed_personal_templates()
    report["personal_layer"] = project.mine_dir().relative_to(root).as_posix()

    # 零字节改动校验
    after = _snapshot(root)
    changed = [rel for rel, digest in before.items() if after.get(rel) != digest]
    removed = [rel for rel in before if rel not in after]
    if changed or removed:
        (root / "project.json").unlink()  # 回滚身份层
        raise RuntimeError(f"收编改动了既有数据，已回滚：changed={changed[:5]} removed={removed[:5]}")
    report["files_after"] = len(after)
    report["byte_identical"] = True
    report["created"] = ["project.json"]
    report["added"] = sorted(rel for rel in after if rel not in before)
    return report
