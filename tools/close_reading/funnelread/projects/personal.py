"""个人项目（personal project）的布局契约与生命周期。

布局约定（v2）::

    <project>/
      project.json                # 身份：标题、来源、范围、状态（可读、可手改状态字段）
      sources/                    # 原始材料 + 登记（sha256、来源、提取链）
      extracted/<sid>/            # 定界层：content/parents/children/manifest（机器生成）
      reading/<sid>/              # 阅读执行层：plan / batches / briefs / resume（机器生成）
      asset/<sid>.json            # 知识真源：结构化资产（机器装配，人工可修订）
      gates/                      # 门禁记录与历史（机器生成）
      releases/                   # 不可变发布快照（机器生成）
      projections/                # 报告/vault/能力包（机器重建）
      mine/                       # 个人层：你的书架、批注、跨书 MOC（永远不覆盖）

两条铁律：
1. **两个命名空间互不写入**：生成器只写 ``sources/extracted/reading/asset/gates/
   releases/projections``；``mine/`` 只属于人，生成器只在初始化时放模板，
   之后绝不触碰既有内容。
2. **项目可移植**：把整个目录拷到另一台机器，``load_project`` 不依赖任何
   仓库相对路径、绝对路径或环境变量。

这与 0.x 的 ``project/<category>/`` 多租户布局不同：0.x 一个类别目录下放多本书，
v2 一个项目就是一本书（或一组同主题材料），类别信息降级为 ``project.json`` 的
标签字段——这样备份、分享、删除都以「一本书」为单位，边界清晰。
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from funnelread.core.store import Store

NAMESPACE_GENERATED = ("extracted", "reading", "asset", "gates", "releases", "projections")
NAMESPACE_PERSONAL = ("mine",)
LAYOUT_DIRS = ("sources",) + NAMESPACE_GENERATED + NAMESPACE_PERSONAL

_SLUG_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


def slugify(title: str) -> str:
    """标题 → 目录名：保留中英文数字，其余折叠为连字符。"""
    slug = _SLUG_RE.sub("-", title.strip()).strip("-")
    return slug or "untitled"


@dataclass
class ProjectManifest:
    """``project.json`` 的模型。身份字段与状态字段分离。"""

    # 身份
    title: str
    slug: str
    project_id: str
    created_at: str
    # 来源与范围
    sources: List[Dict] = field(default_factory=list)  # [{source_id, path, sha256, kind}]
    scope: str = "full"          # full | thematic
    reading_mode: str = "fresh"   # fresh | incremental
    target_chapters: List[str] = field(default_factory=list)
    target_themes: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    reader: Dict = field(default_factory=dict)   # {runner, cli_llm: {...}}
    # 状态（可手改）
    status: str = "inbox"         # inbox | reading | read | archived
    schema_version: str = "2.0"
    arch_version: str = ""

    def to_dict(self) -> Dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict) -> "ProjectManifest":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})

    @classmethod
    def load(cls, path: str | Path) -> "ProjectManifest":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path


class PersonalProject:
    """一个个人阅读项目。所有路径都是项目相对路径，无仓库耦合。"""

    def __init__(self, root: str | Path, manifest: ProjectManifest):
        self.root = Path(root).resolve()
        self.manifest = manifest

    # ---------- 构造 ----------

    @classmethod
    def create(cls, root: str | Path, title: str, *, scope: str = "full", tags: Optional[List[str]] = None) -> "PersonalProject":
        root = Path(root).resolve()
        if (root / "project.json").exists():
            raise FileExistsError(f"project already exists: {root}")
        root.mkdir(parents=True, exist_ok=True)
        for name in LAYOUT_DIRS:
            (root / name).mkdir(exist_ok=True)
        manifest = ProjectManifest(
            title=title,
            slug=slugify(title),
            project_id=f"p-{slugify(title)[:24]}-{datetime.now(timezone.utc).strftime('%Y%m%d')}",
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            scope=scope,
            tags=list(tags or []),
            arch_version=__import__("funnelread").ARCH_VERSION,
        )
        manifest.save(root / "project.json")
        project = cls(root, manifest)
        project._seed_personal_templates()
        return project

    @classmethod
    def load(cls, root: str | Path) -> "PersonalProject":
        root = Path(root).resolve()
        manifest_path = root / "project.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"not a FunnelRead project: {manifest_path}")
        return cls(root, ProjectManifest.load(manifest_path))

    # ---------- 路径 ----------

    @property
    def store(self) -> Store:
        """项目级内容寻址存储：``<root>/.funnelread/``。"""
        return Store(self.root / ".funnelread")

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)

    def sources_dir(self) -> Path:
        return self.path("sources")

    def extracted_dir(self, source_id: str) -> Path:
        """定界层目录。优先 ``extracted/<sid>/``；否则按 manifest 的 source_id 发现
        （兼容 0.x 的 slug 命名，如 ``extracted/pdf-li-daxiao/``）。"""
        direct = self.path("extracted", source_id)
        if (direct / "manifest.json").exists():
            return direct
        base = self.path("extracted")
        if base.exists():
            for candidate in sorted(base.iterdir()):
                manifest = candidate / "manifest.json"
                if not manifest.is_file():
                    continue
                try:
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                if data.get("source_id") == source_id:
                    return candidate
        return direct

    def reading_dir(self, source_id: str) -> Path:
        return self.path("reading", source_id)

    def asset_path(self, source_id: str) -> Path:
        """知识真源路径。

        新布局在 ``asset/<sid>.json``；收编的 0.x 项目真源在 ``single/*.json``
        （按资产里的 source_ids 反查）。同一份真源只有一个家，不为新布局复制。
        """
        modern = self.path("asset", f"{source_id}.json")
        if modern.exists():
            return modern
        singles = self.path("single")
        if singles.exists():
            for candidate in sorted(singles.glob("*.json")):
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                ids = (data.get("metadata") or {}).get("source_ids") or []
                if source_id in ids:
                    return candidate
        return modern

    def gates_dir(self) -> Path:
        return self.path("gates")

    def releases_dir(self) -> Path:
        return self.path("releases")

    def projections_dir(self) -> Path:
        return self.path("projections")

    def mine_dir(self) -> Path:
        """个人层命名空间。优先 ``mine/``；若项目沿用 0.x vault 布局，则映射到
        ``obsidian/个人层/``——同一份用户内容只有一个家，不复制、不搬迁。"""
        modern = self.path("mine")
        if modern.exists():
            return modern
        legacy = self.path("obsidian", "个人层")
        if legacy.exists():
            return legacy
        return modern

    # ---------- 个人层 ----------

    def _seed_personal_templates(self) -> None:
        """只在初始化时放一次模板；已有内容绝不覆盖。"""
        templates = {
            "00 我的书架.md": "# 我的书架\n\n状态：{status}\n进度：\n评分：\n下一步：\n",
            "01 我的批注.md": "# 我的批注\n\n## 待验证\n\n## 我不同意\n\n## 我的案例\n\n## 反向链接\n",
            "02 跨书 MOC.md": "# 跨书 MOC\n\n（把跨项目的问题与线索写在这里。）\n",
        }
        mine = self.mine_dir()
        mine.mkdir(parents=True, exist_ok=True)
        for name, body in templates.items():
            target = mine / name
            if not target.exists():
                target.write_text(body, encoding="utf-8")

    # ---------- 来源登记 ----------

    def add_source(self, path: str | Path, source_id: str, *, kind: str = "book") -> Dict:
        """登记一份来源材料（拷贝进项目 + sha256）。返回登记记录。"""
        from funnelread.core.store import sha256_file

        path = Path(path).resolve()
        target = self.sources_dir() / f"{source_id}-{path.name}"
        if not target.exists():
            target.write_bytes(path.read_bytes())
        record = {
            "source_id": source_id,
            "path": target.name,
            "original_name": path.name,
            "sha256": sha256_file(target),
            "kind": kind,
            "bytes": target.stat().st_size,
        }
        self.manifest.sources = [s for s in self.manifest.sources if s["source_id"] != source_id]
        self.manifest.sources.append(record)
        self.save()
        return record

    def save(self) -> Path:
        return self.manifest.save(self.root / "project.json")

    # ---------- 状态 ----------

    def status_report(self) -> Dict:
        """项目体检：各层是否存在、状态、来源与个人层文件数。"""
        report: Dict = {
            "title": self.manifest.title,
            "status": self.manifest.status,
            "scope": self.manifest.scope,
            "sources": len(self.manifest.sources),
            "layers": {},
            "mine_files": sorted(p.name for p in self.mine_dir().glob("*.md")) if self.mine_dir().exists() else [],
        }
        checks = {
            "sources": lambda: any(self.sources_dir().iterdir()),
            "extracted": lambda: self.path("extracted").exists() and any(self.path("extracted").iterdir()),
            "reading": lambda: self.path("reading").exists() and any(self.path("reading").iterdir()),
            "asset": lambda: self.path("asset").exists() and any(self.path("asset").glob("*.json")),
            "gates": lambda: self.path("gates").exists() and any(self.path("gates").glob("*.json")),
            "releases": lambda: self.path("releases").exists() and any(self.path("releases").iterdir()),
            "projections": lambda: self.path("projections").exists() and any(self.path("projections").iterdir()),
        }
        # 收编项目沿用 0.x 子树名：同一层在旧位置也算存在，避免误报"缺失"
        legacy_aliases = {
            "asset": ("single", "multi"),
            "gates": ("quality",),
            "releases": ("reanalysis",),
            "projections": ("obsidian",),
            "reading": ("briefs",),
        }
        for name, probe in checks.items():
            try:
                present = bool(probe())
            except OSError:
                present = False
            if not present:
                for alias in legacy_aliases.get(name, ()):
                    alias_path = self.path(alias)
                    if alias_path.exists() and any(alias_path.iterdir()):
                        present = True
                        report.setdefault("legacy_layers", {})[name] = alias
                        break
            report["layers"][name] = present
        report["reading_cost"] = self._reading_cost()
        return report

    def _reading_cost(self) -> Dict:
        """上次阅读的代价：读了几章、产出多少 claim、输入多少字符。"""
        total: Dict = {"chapters_read": 0, "claims": 0, "input_chars": 0, "sources": 0}
        base = self.path("reading")
        if not base.exists():
            return total
        for progress_path in base.glob("*/progress.json"):
            try:
                data = json.loads(progress_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            stats = data.get("stats") or {}
            total["sources"] += 1
            for key in ("chapters_read", "claims", "input_chars"):
                total[key] += int(stats.get(key) or 0)
            if not stats:
                # 旧进度文件没有 stats：从简报重建（真实痕迹，不猜）
                briefs_dir = progress_path.parent / "briefs"
                if briefs_dir.exists():
                    for brief_path in briefs_dir.glob("*.json"):
                        try:
                            brief = json.loads(brief_path.read_text(encoding="utf-8"))
                        except (json.JSONDecodeError, OSError):
                            continue
                        total["chapters_read"] += 1
                        total["claims"] += len(brief.get("claims") or [])
                        total["input_chars"] += int(brief.get("input_chars") or 0)
        return total


# ---------- 模块级便捷函数 ----------


def create_project(root: str | Path, title: str, **kwargs) -> PersonalProject:
    return PersonalProject.create(root, title, **kwargs)


def load_project(root: str | Path) -> PersonalProject:
    return PersonalProject.load(root)
