"""ReadingSession —— 可恢复的阅读会话（引擎核心）。

一次会话把一本书真正读完并留下可核对的痕迹：

1. ``prepare``   定界：文本 → 章/段/锚点，写出提取层；
2. ``plan``      切批：按字数把章节打包（纯函数，可复现）；
3. ``read``      逐章精读：调用 ``reader.read_chapter``，简报落盘。**可恢复**：
                 已完成章节记在 ``progress.json``，重跑只补未完成章节；
4. ``merge``     跨章合并：相似 claim 聚成候选论点（只做减法）；
5. ``assemble``  装配 schema 1.3 资产，并按锚点反推章节处置；
6. ``gate``     门禁：进程内确定性检查；
7. ``release``   发布：不可变快照 + 最佳指针。

执行体由构造函数注入（``ReadingPort``）。引擎、门禁、投影都不知道它是谁，
也不调用任何模型——这是智能体解耦的边界。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Protocol

from funnelread.core.contract import ChapterDisposition, ReadingContract
from funnelread.core.gates import GateContext, gates_ok, run_gates
from funnelread.core.prepare import PreparedBook, from_markers, parse_text, write_extracted
from funnelread.core.refs import AnchorIndex
from funnelread.core.store import sha256_bytes, sha256_file
from funnelread.engine.assemble import assemble_asset
from funnelread.engine.disposition import claim_inventory
from funnelread.engine.merge import merge_briefs
from funnelread.engine.planner import BatchPlan, plan_batches
from funnelread.engine.port import BaseReader, ReadingTask

MANIFEST_SHA = "source_manifest_sha256"

# 前言类标题：这些章节不是作者的正文论证，逐章精读它们是浪费。
# 匹配规则保守（整章标题相等或以其开头），且结果**可配置、透明**：
# 跳过的章会记进 progress 的 front_matter_skipped，不删任何数据。
FRONT_MATTER_TITLES = ("版权信息", "版权页", "序", "前言", " Preface", "Preface",
                       "Foreword", "序言", "引言", "译者序", "出版说明", "致谢",
                       "内容简介", "编辑推荐", "名人推荐", "媒体评论", "目录")

# 需要全文相等（避免"序论"这类正文章被误杀）
FRONT_MATTER_EXACT = ("序", "前言", "序言", "引言", "目录", "Preface", "Foreword",
                      "版权信息", "版权页", "译者序", "出版说明", "致谢",
                      "内容简介", "编辑推荐", "名人推荐", "媒体评论")


def front_matter_chapters(book) -> set:
    """识别前言类章节。正文标题命中 FRONT_MATTER_EXACT 才跳过。"""
    skipped = set()
    for chapter in book.chapters:
        title = str(chapter.heading or "").strip()
        if not title:
            continue
        if title in FRONT_MATTER_EXACT or title.startswith("版权信息"):
            skipped.add(chapter.chapter_id)
    return skipped


class ProjectLike(Protocol):
    """引擎需要的项目能力（结构类型）。

    引擎不 import 具体项目实现——依赖倒置：任何提供这些成员的对象都能驱动会话，
    包括另一个平台的项目容器。这正是"多端可复用"在类型层面的保证。
    """

    root: Path
    manifest: object

    def extracted_dir(self, source_id: str) -> Path: ...
    def reading_dir(self, source_id: str) -> Path: ...
    def asset_path(self, source_id: str) -> Path: ...
    def gates_dir(self) -> Path: ...
    def releases_dir(self) -> Path: ...


@dataclass
class SessionResult:
    """一次会话的结构化结果，供 CLI / Web / 其他端直接消费。"""

    source_id: str
    chapters: int
    chapters_read: int
    claims: int
    arguments: int
    gates_ok: bool
    gates: List[Dict]
    asset_path: str = ""
    release_version: str = ""

    def to_dict(self) -> Dict:
        return asdict(self)


class ReadingSession:
    """对一个项目的一个来源执行完整阅读。"""

    def __init__(self, project: "ProjectLike", reader: BaseReader, source_id: str):
        self.project = project
        self.reader = reader
        self.source_id = source_id
        self.reading_dir = project.reading_dir(source_id)
        self.reading_dir.mkdir(parents=True, exist_ok=True)
        (self.reading_dir / "briefs").mkdir(exist_ok=True)
        self._book: Optional[PreparedBook] = None
        self.draft_path: Optional[Path] = None

    # ---------- 进度 ----------

    def _progress_path(self) -> Path:
        return self.reading_dir / "progress.json"

    def _load_progress(self) -> Dict:
        path = self._progress_path()
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {"completed_chapters": [], "reader": ""}

    def _save_progress(self, progress: Dict) -> None:
        progress["completed_chapters"] = sorted(progress["completed_chapters"])
        progress["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._progress_path().write_text(
            json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- 1. 定界 ----------

    def prepare(self, text: str, *, title: str = "", source_name: str = "",
                structure_map: Optional[List[dict]] = None) -> PreparedBook:
        book = parse_text(text, title or self.project.manifest.title, self.source_id,
                          structure_map=structure_map)
        write_extracted(book, self.project.extracted_dir(self.source_id),
                         source_sha256=sha256_bytes(text.encode("utf-8")),
                         source_name=source_name, source_bytes=len(text.encode("utf-8")))
        self._book = book
        # 定界变了，旧简报的锚点可能失效：清空阅读痕迹，避免旧简报冒充新阅读
        for old in (self.reading_dir / "briefs").glob("*.json"):
            old.unlink()
        self._save_progress({"completed_chapters": [], "reader": ""})
        return book

    def load_prepared(self) -> PreparedBook:
        """从提取层的**权威标记**重建章节结构（会话恢复不依赖内存对象）。

        锚点逐字沿用 content.md 的标记，不按标题重新推导——重新推导会丢章、
        也会让段落编号与既有资产引用错位。
        """
        extract_dir = self.project.extracted_dir(self.source_id)
        content = (extract_dir / "content.md").read_text(encoding="utf-8")
        manifest = json.loads((extract_dir / "manifest.json").read_text(encoding="utf-8"))
        book = from_markers(content, self.source_id, manifest.get("title", self.source_id))
        book.structure_origin = manifest.get("details", {}).get("structure_origin", "markers")
        self._book = book
        return book

    def book(self) -> PreparedBook:
        if self._book is None:
            self._book = self.load_prepared()
        return self._book

    # ---------- 2. 切批 ----------

    def plan(self, target_chars: int = 12_000) -> BatchPlan:
        return plan_batches(self.book().chapter_texts(), self.source_id, target_chars)

    # ---------- 3. 阅读 ----------

    def read(self, *, target_chars: int = 12_000, reread: bool = False,
             only_chapters: Optional[List[str]] = None,
             progress: Optional["Progress"] = None,
             skip_front_matter: bool = True) -> Dict:
        """逐章精读，返回进度。

        ``reread=True``：忽略已有简报全部重读。
        ``only_chapters``：只重读指定章，其余简报保留（增量维护大书用）。
        """
        book = self.book()
        plan = self.plan(target_chars)
        progress_state = self._load_progress()
        done: List[str] = [] if reread else list(progress_state.get("completed_chapters", []))
        reader_name = type(self.reader).__name__
        if progress_state.get("reader") not in ("", reader_name) and not reread:
            # 换了执行体：旧简报属于另一种读法，不能冒充本次阅读
            done = []
        from funnelread.engine.progress import (
            CHAPTER_DONE, CHAPTER_FAILED, CHAPTER_START, Progress,
        )

        if progress is None:
            progress = Progress(source_id=self.source_id)
        wanted = set(only_chapters) if only_chapters else None
        if wanted is not None:
            unknown = wanted - {c.chapter_id for c in book.chapters}
            if unknown:
                raise KeyError(f"不存在的章节: {sorted(unknown)}")
            done = [c for c in done if c not in wanted]
        skip_front = front_matter_chapters(book) if skip_front_matter else set()
        if skip_front:
            if progress is not None:
                skipped_names = ", ".join(sorted(skip_front))
                progress.emit("phase", name=f"跳过前言类章节：{skipped_names}")
            # 读全部时也要真正过滤（不只 wanted 模式）
            if wanted is None:
                wanted = {c.chapter_id for c in book.chapters} - skip_front
            else:
                wanted -= skip_front
        progress.total_chapters = sum(
            1 for c in book.chapters
            if (wanted is None or c.chapter_id in wanted) and c.chapter_id not in done
        )
        for batch in plan.batches:
            for chapter_id in batch.chapter_ids:
                if wanted is not None and chapter_id not in wanted:
                    continue
                if chapter_id in done:
                    continue
                chapter = next(c for c in book.chapters if c.chapter_id == chapter_id)
                task = ReadingTask(
                    source_id=self.source_id,
                    chapter_id=chapter_id,
                    title=chapter.heading,
                    text=book.anchored_text(chapter_id),
                    scope=self.project.manifest.scope,
                )
                progress.emit(CHAPTER_START, chapter_id=chapter_id, title=chapter.heading)
                try:
                    brief = self.reader.read_chapter(task)
                except Exception as exc:  # noqa: BLE001 - 单章失败不毁整本
                    progress.failed += 1
                    progress.emit(CHAPTER_FAILED, chapter_id=chapter_id, error=str(exc))
                    continue
                path = self.reading_dir / "briefs" / f"{chapter_id}.json"
                path.write_text(json.dumps(asdict(brief), ensure_ascii=False, indent=2),
                                encoding="utf-8")
                done.append(chapter_id)
                stats = progress_state.setdefault("stats", {})
                stats["chapters_read"] = stats.get("chapters_read", 0) + 1
                stats["claims"] = stats.get("claims", 0) + len(brief.claims)
                stats["input_chars"] = stats.get("input_chars", 0) + len(task.text)
                progress.completed += 1
                progress.claims += len(brief.claims)
                progress.input_chars += len(task.text)
                progress.emit(CHAPTER_DONE, chapter_id=chapter_id, claims=len(brief.claims))
                progress_state.update(completed_chapters=sorted(done), reader=reader_name)
                self._save_progress(progress_state)
        return progress_state

    def briefs(self) -> List[dict]:
        return [json.loads(p.read_text(encoding="utf-8"))
                for p in sorted((self.reading_dir / "briefs").glob("*.json"))]

    # ---------- 4. 合并 ----------

    def merge(self) -> Dict:
        merged = merge_briefs(self.briefs())
        review = self.reader.review_merge(
            {"clusters": merged["clusters"], "stats": merged["stats"]})
        merged["review"] = review
        merged["review_approved"] = bool(review.get("approved", False))
        path = self.reading_dir / "merge.json"
        path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        return merged

    # ---------- 5. 装配 ----------

    def contract(self) -> ReadingContract:
        m = self.project.manifest
        return ReadingContract(
            scope=m.scope,
            reading_mode=m.reading_mode,
            target_chapters=list(m.target_chapters),
            target_themes=list(m.target_themes),
            source_manifest_sha256=sha256_file(
                self.project.extracted_dir(self.source_id) / "manifest.json"),
        )

    def assemble(self, merged: Dict, *, reader_status: str = "not_tested") -> Dict:
        book = self.book()
        headings = {c.chapter_id: c.heading for c in book.chapters}
        contract = self.contract()
        backend, gaps = self._source_provenance()
        asset = assemble_asset(
            self.source_id,
            self.project.manifest.title,
            merged,
            headings,
            contract=contract,
            dispositions=[],
            reader_status=reader_status,
            missing_information=list(book.warnings),
            reader_name=type(self.reader).__name__,
            source_backend=backend,
            source_known_gaps=gaps,
            source_text_length=book.char_count(),
        )
        asset_path = self.project.asset_path(self.source_id)
        # Adopted single/ assets contain editorial decisions that cannot be rebuilt
        # from v2 briefs. Keep their rereads and gate results in a separate draft.
        if asset_path.parent == self.project.root / "single":
            self.draft_path = self.reading_dir / "draft" / "asset.json"
            asset_path = self.draft_path
            asset["metadata"]["reading_contract"]["chapter_disposition_file"] = "chapter-disposition.json"
        asset_path.parent.mkdir(parents=True, exist_ok=True)
        asset_path.write_text(json.dumps(asset, ensure_ascii=False, indent=2), encoding="utf-8")
        self.write_disposition(asset)
        return asset

    def _source_provenance(self) -> tuple:
        """从 manifest 读提取后端与已知缺口，供来源状态推导。

        manifest 缺失或损坏时返回 ``("", [])``——按未知后端处理，宁保守不乐观。
        """
        extract_dir = self.project.extracted_dir(self.source_id)
        manifest_path = extract_dir / "manifest.json"
        if not manifest_path.is_file():
            return "", []
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "", []
        extraction = manifest.get("extraction") or {}
        backend = str(extraction.get("backend") or "")
        gaps: List[str] = []
        for key in ("known_gaps", "missing"):
            value = extraction.get(key)
            if isinstance(value, list):
                gaps.extend(str(item) for item in value if item)
        quality_path = extract_dir / "quality.json"
        if quality_path.is_file():
            try:
                quality = json.loads(quality_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                quality = {}
            missing_pages = quality.get("missing_pages") or []
            if isinstance(missing_pages, list) and missing_pages:
                gaps.append(f"缺 {len(missing_pages)} 页：{missing_pages[:5]}")
        return backend, gaps

    def write_disposition(self, asset: Dict) -> List[ChapterDisposition]:
        """按资产实际锚点反推章节处置，写出 reading/chapter-disposition.json。"""
        from funnelread.engine.disposition import build_disposition, coverage_stats

        book = self.book()
        cited = set()
        for argument in asset.get("core_arguments", []):
            for ref in argument.get("source_refs", []):
                chapter = ref.split("#", 1)[-1].split("-P")[0]
                if chapter.startswith("C"):
                    cited.add(chapter)
        inventory = claim_inventory(self.briefs())
        result: List[ChapterDisposition] = []
        for chapter in book.chapters:
            cid = chapter.chapter_id
            if cid in cited:
                result.append(ChapterDisposition(cid, "read_cited", "资产锚点反推：有论点引用本章"))
            elif inventory.get(cid, 0) > 0:
                result.append(ChapterDisposition(cid, "read_background", "本章有简报 claim，但无全书论点引用"))
            else:
                result.append(ChapterDisposition(cid, "not_read", "本章无阅读痕迹"))
        record = {
            "source_id": self.source_id,
            "scope": self.project.manifest.scope,
            "derived_from": "asset source_refs（锚点反推，不由计划清单填写）",
            "stats": coverage_stats({c.chapter_id: len(c.paragraphs) for c in book.chapters}, result),
            "chapters": [asdict(d) for d in result],
        }
        directory = self.draft_path.parent if self.draft_path else self.reading_dir
        path = directory / "chapter-disposition.json"
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

    def dispositions(self) -> List[ChapterDisposition]:
        if self.draft_path:
            path = self.draft_path.parent / "chapter-disposition.json"
        elif self.project.asset_path(self.source_id).parent == self.project.root / "single":
            quality = self.project.extracted_dir(self.source_id) / "quality"
            path = quality / "chapter-disposition-full.json"
            if not path.exists():
                path = quality / "chapter-disposition.json"
        else:
            path = self.reading_dir / "chapter-disposition.json"
        if not path.is_file():
            return []
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("source_id", self.source_id) != self.source_id:
            return []
        expected = record.get("source_manifest_sha256")
        if expected and expected.lower() != self.contract().source_manifest_sha256.lower():
            return []
        return [ChapterDisposition(
            chapter_id=c["chapter_id"], status=c["status"], reason=c.get("reason", ""),
            claim_count=c.get("claim_count", 0),
        ) for c in record["chapters"]]

    # ---------- 6. 门禁 ----------

    def gate(self, profile: str = "standard", *, asset: Optional[Dict] = None) -> List:
        asset_path = self.draft_path or self.project.asset_path(self.source_id)
        if asset is None:
            asset = json.loads(asset_path.read_text(encoding="utf-8"))
        anchors = AnchorIndex.from_extract_dir(self.project.extracted_dir(self.source_id))
        legacy = asset_path.parent == self.project.root / "single"
        # Legacy dispositions cover only chapters that have at least one paragraph.
        chapters = {c.chapter_id: len(c.paragraphs) for c in self.book().chapters
                    if c.paragraphs or not legacy}
        ctx = GateContext(
            asset=asset,
            anchors=anchors,
            contract=self.contract(),
            dispositions=self.dispositions(),
            chapters_with_text=chapters,
            claim_inventory={} if legacy else claim_inventory(self.briefs()),
        )
        reports = run_gates(ctx, profile)
        gates_dir = self.draft_path.parent if self.draft_path else self.project.gates_dir()
        out = gates_dir / f"{self.source_id}-{profile}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({
            "source_id": self.source_id,
            "profile": profile,
            "ok": gates_ok(reports),
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "asset_sha256": sha256_file(asset_path),
            "gates": [r.to_dict() for r in reports],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return reports

    @staticmethod
    def _latest_release(releases: Path) -> Optional[Dict]:
        """取编号最大的已发布版本记录。"""
        candidates = []
        for path in releases.glob("v*.json"):
            suffix = path.stem[1:]
            if suffix.isdigit():
                candidates.append((int(suffix), path))
        if not candidates:
            return None
        _number, path = max(candidates)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None

    # ---------- 7. 发布 ----------

    def release(self, *, version: str = "", promote: bool = True) -> Dict:
        """写不可变发布清单；``promote`` 时原子更新 best.json。"""
        if self.draft_path:
            raise RuntimeError(f"旧项目重读草稿保存在 {self.draft_path}，请先对照原资产复核。")
        asset_path = self.project.asset_path(self.source_id)
        asset = json.loads(asset_path.read_text(encoding="utf-8"))
        manifest_path = self.project.extracted_dir(self.source_id) / "manifest.json"
        gates = sorted(self.project.gates_dir().glob(f"{self.source_id}-*.json"))
        gate_records = [json.loads(p.read_text(encoding="utf-8")) for p in gates]
        releases = self.project.releases_dir() / self.source_id
        releases.mkdir(parents=True, exist_ok=True)
        # 幂等：资产与上次发布完全相同则不重复发版，避免发布链被同哈希版本撑大
        if not version:
            previous = self._latest_release(releases)
            if previous and previous.get("asset", {}).get("sha256") == sha256_file(asset_path):
                return {**previous, "unchanged": True}
        if not version:
            numbers = [int(p.stem[1:]) for p in releases.glob("v*.json") if p.stem[1:].isdigit()]
            version = f"v{(max(numbers) + 1) if numbers else 1}"
        record = {
            "source_id": self.source_id,
            "version": version,
            "released_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "asset": {"path": asset_path.relative_to(self.project.root).as_posix(),
                      "sha256": sha256_file(asset_path)},
            "source_manifest_sha256": sha256_file(manifest_path),
            "scope": asset.get("metadata", {}).get("reading_contract", {}).get("scope"),
            "reader_status": asset.get("metadata", {}).get("reader_status"),
            "reader": asset.get("metadata", {}).get("reader"),
            "gates": gate_records,
        }
        target = releases / f"{version}.json"
        if target.exists():
            raise FileExistsError(f"release {version} already exists (immutable): {target}")
        target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        if promote:
            best_path = self.project.releases_dir() / "best.json"
            best = json.loads(best_path.read_text(encoding="utf-8")) if best_path.exists() else {}
            best.setdefault("books", {})[self.source_id] = {
                "best_version": version,
                "asset_sha256": record["asset"]["sha256"],
                "release": target.relative_to(self.project.root).as_posix(),
            }
            tmp = best_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(best, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(best_path)
        return record
