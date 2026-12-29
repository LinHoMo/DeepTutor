"""Turn a DeepTutor material into a local, page-addressable reading project.

    python tools/reading_project.py run MATERIAL_ID
    python tools/reading_project.py status --project PROJECT_DIR
    python tools/reading_project.py locate S001#C001-P0001 --project PROJECT_DIR
    python tools/reading_project.py check --project PROJECT_DIR --profile audit

The offline reader extracts source sentences and reuses verified chapter studies.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from filelock import FileLock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "tools" / "close_reading"
sys.path.insert(0, str(ENGINE))

from funnelread.core.gates import PROFILES, gates_ok
from funnelread.core.ident import format_paragraph_ref, parse_ref
from funnelread.core.store import sha256_bytes, sha256_file
from funnelread.engine.session import ReadingSession
from funnelread.projections import render_report_v1
from funnelread.projects.personal import create_project, load_project
from funnelread.readers import DeterministicReader
from funnelread.toolchain.core.prepare_book import PreparationError, prepare_book
from funnelread.toolchain.lib.blocks import iter_blocks
from funnelread.toolchain.lib.source_registry import (
    asset_files,
    discover_sources,
    packs_directory,
)

SID = "S001"  # One material per project. The local material ID is kept separately.
SOURCE_MAP = "reading-source.json"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def snapshot(store, material_id: str) -> tuple[dict, str]:
    from deeptutor.reading.chapter_study import _passages, chapter_scope
    from deeptutor.reading.knowledge_capture import _PLACEHOLDER

    material = store.manifest(material_id)
    scope = chapter_scope(store, material_id, 1)
    chapters = scope["chapters"]
    paged = material.unit == "page"
    if len(chapters) > 999:
        raise ValueError("章节数量超过精读内核的 999 章上限。")
    source = {
        "material_id": material.material_id,
        "revision": material.revision,
        "title": material.title or material.filename,
        "source_hash": material.source_hash,
        "extractor": material.extractor,
        "render_mode": material.render_mode,
        "unit": material.unit,
        "unit_count": material.unit_count,
        "chapters": chapters,
        "gaps": [],
        "partial": [],
        "skipped": [],
        "anchors": {},
    }
    # Explicit HTML headings and preformatted blocks keep Markdown in the book
    # (e.g. a line starting with '#') from changing calibrated chapter boundaries.
    lines = ['\ufeff<!doctype html><meta charset="utf-8">']
    for number, chapter in enumerate(chapters, 1):
        cid = f"C{number:03d}"
        chapter["chapter_id"] = cid
        title = escape(" ".join(chapter["title"].split()))
        index = 0
        for locator in range(chapter["start"], chapter["end"] + 1):
            text = store.unit_text(material_id, locator)
            passages = _passages(text, max(1, len(text)), is_page=paged)
            cursor = 0
            partial = bool(_PLACEHOLDER.search(text))
            for passage in passages:
                # Split blank lines and reserved comments before the inner
                # parser sees them. No paragraph crosses a unit or omitted span.
                parts = re.split(r"\n[ \t]*\n+|<!--.*?-->", passage, flags=re.DOTALL)
                for part in parts:
                    body = part.strip()
                    if not body:
                        continue
                    start = text.index(body, cursor)
                    cursor = start + len(body)
                    marker = f"<!-- Page {locator} -->" if paged else ""
                    if not index:
                        lines.append(f"{marker}<h1>{title}</h1>")
                    index += 1
                    if index > 9999:
                        raise ValueError(f"{cid} 的段落数量超过精读内核上限。")
                    ref = format_paragraph_ref(SID, cid, index)
                    source["anchors"][ref] = {
                        "locator": locator,
                        "start": start,
                        "end": cursor,
                        "sha256": digest(body),
                    }
                    lines.append(f"{marker}<pre>{escape(body)}</pre>")
            if not cursor:
                key = "gaps" if partial or not text.strip() else "skipped"
                source[key].append(locator)
            elif partial:
                source["partial"].append(locator)
        if not index:
            # Preserve the original chapter numbers, even for an empty scan.
            lines.append(f"<h1>{title}</h1>")
    if not source["anchors"]:
        raise ValueError("资料没有可提取的正文，请先补充文字或 OCR。")
    if (
        scope["revision"] != material.revision
        or store.manifest(material_id).revision != material.revision
    ):
        raise ValueError("读取期间资料版本发生变化，请重试。")
    return source, "\n".join(lines)


def verify(project, source: dict) -> None:
    """Check every extracted paragraph against its exact ReadingStore slice."""
    directory = project.extracted_dir(SID)
    blocks = iter_blocks((directory / "content.md").read_text(encoding="utf-8"))
    expected = dict(source["anchors"])
    for block in blocks:
        if block.kind != "paragraph":
            continue
        span = expected.pop(block.ref, None)
        if not span or digest(block.text) != span["sha256"]:
            raise ValueError(f"{block.ref} 的段落与阅读资料不符。")
        if source["unit"] == "page" and block.pages != [span["locator"]]:
            raise ValueError(f"{block.ref} 的原页归属不符。")
    if expected:
        raise ValueError(f"精读项目缺少 {len(expected)} 个正文段落。")


def ingest(root: Path, source: dict, html: str):
    if root.exists():
        if not (root / SOURCE_MAP).is_file() or read_json(root / SOURCE_MAP) != source:
            raise ValueError("项目已存在且来源不同，请指定新路径或使用默认的版本目录。")
        project = load_project(root)
        stored = project.sources_dir() / f"{SID}-reading.html"
        if sha256_file(stored) != digest(html):
            raise ValueError("已登记的正文发生变化，请另选项目目录。")
        verify(project, source)
        return project, True

    # Only expose an initialized project after all anchors have round-tripped.
    with TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "project"
        project = create_project(stage, source["title"])
        book = Path(tmp) / "reading.html"
        book.write_bytes(html.encode("utf-8"))
        record = project.add_source(book, SID)
        gaps = [
            f"{label} {source[key]}"
            for key, label in (
                ("gaps", "缺少可读文字的位置"),
                ("partial", "有图片占位的位置"),
            )
            if source[key]
        ]
        prepare_book(
            project.sources_dir() / record["path"],
            project.extracted_dir(SID),
            SID,
            title=source["title"],
            source_path="sources/" + record["path"],
            source_pages=source["unit_count"] if source["unit"] == "page" else None,
            extraction_report={
                "backend": "deeptutor",
                "tool": "ReadingStore",
                "known_gaps": gaps,
                "params": {
                    k: source[k]
                    for k in ("material_id", "revision", "extractor", "unit")
                },
            },
        )
        verify(project, source)
        project.path(SOURCE_MAP).write_text(
            json.dumps(source, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        stage.rename(root)
    return load_project(root), False


def check_native(project, profile: str) -> dict:
    if not project.asset_path(SID).is_file():
        raise ValueError("该项目已建库，尚未生成资产。请先执行 run。")
    session = ReadingSession(project, DeterministicReader(), SID)
    reports = session.gate(profile)
    return {
        "ok": gates_ok(reports),
        "profile": profile,
        "gates": {r.name: r.ok for r in reports},
        "violations": [v for report in reports for v in report.violations],
    }


def run(project) -> dict:
    asset = project.asset_path(SID)
    reused = asset.is_file()
    if not reused:
        session = ReadingSession(project, DeterministicReader(), SID)
        progress = session.read(skip_front_matter=False)
        if len(progress["completed_chapters"]) != len(session.book().chapters):
            raise RuntimeError("部分章节读取失败，重新运行可接续未完成的章节。")
        session.assemble(session.merge())
    result = check_native(project, "standard")
    result.update(
        asset=str(asset),
        asset_reused=reused,
        reader=read_json(asset)["metadata"].get("reader"),
    )
    if not result["ok"]:
        return result
    report = project.projections_dir() / SID / "report.md"
    link = project.store.links / SID / "report.md"
    if not (
        report.is_file()
        and link.is_file()
        and read_json(link)["meta"]["asset_sha256"] == sha256_file(asset)
        and project.store.resolve(link) == report.read_bytes()
    ):
        render_report_v1(project, SID)
    result["report"] = str(report)
    return result


def project_studies(store, project, source: dict) -> dict:
    """Project only grounded chapter answers, never personal annotations or model output as source."""
    from deeptutor.reading.chapter_study import _current_study, _study_path
    from deeptutor.reading.store import _read_json
    from deeptutor.services.file_io import atomic_write_text

    mid = source["material_id"]
    output = project.projections_dir() / SID / "chapter-studies.md"
    count = 0
    rows = [
        f"# {escape(source['title'])} · 章节精读",
        "",
        f"资料 {mid}，版本 {source['revision']}",
        "",
    ]
    for chapter in source["chapters"]:
        scope = {**chapter, "revision": source["revision"], "unit": source["unit"]}
        try:
            study = _read_json(_study_path(store, mid, scope))
        except (ValueError, RecursionError):
            continue
        if not study or not _current_study(store, mid, scope, study):
            continue
        count += 1
        rows.extend([f"## {escape(chapter['title'])}", ""])
        for item in study["sections"]:
            loc = item["locator"]
            position = f"第 {loc} 页" if source["unit"] == "page" else f"位置 {loc}"
            quote = escape(item["quote"]).replace("\n", "\n> ")
            rows.extend(
                [
                    f"### {item['label']}",
                    "",
                    f"原文（{position}）",
                    "",
                    f"> {quote}",
                    "",
                    f"**{item['kind']}** {escape(item['explanation'])}",
                    "",
                ]
            )
    if not count and not output.exists():
        return {"cached_chapters": 0}
    if not count:
        rows.append("暂无与当前原文相符的章节精读。")
    content = "\n".join(rows)
    if not output.exists() or output.read_text(encoding="utf-8") != content:
        atomic_write_text(output, content)
    return {"cached_chapters": count, "study_report": str(output)}


def locate(store, project, ref: str) -> dict:
    source = read_json(project.path(SOURCE_MAP))
    span = source["anchors"].get(ref)
    if not span:
        raise ValueError("找不到段落。请使用完整锚点，例如 S001#C001-P0001。")
    mid = source["material_id"]
    revision = source["revision"]
    locator = span["locator"]
    base = f"/api/reading/materials/{mid}"
    current = store.manifest(mid).revision == revision
    if current:
        text = store.unit_text(mid, locator)
    else:
        text = store.revision_unit_text(mid, revision, locator)
        base += f"/revisions/{revision}"
    quote = text[span["start"] : span["end"]]
    if digest(quote) != span["sha256"]:
        raise ValueError("阅读资料的原文已变化，请重新建库。")
    cid = parse_ref(ref)["chapter"]
    result = {
        "material_id": mid,
        "revision": revision,
        "ref": ref,
        "quote": quote,
        "chapter": next(c for c in source["chapters"] if c["chapter_id"] == cid),
        "unit": source["unit"],
        "locator": locator,
        "unit_url": f"{base}/units/{locator}",
    }
    if current and source["render_mode"] == "pdf":
        result["pdf_url"] = f"{base}/raw#page={locator}"
    return result


def status(root: Path) -> dict:
    sources = discover_sources(root)
    result = {
        "project": str(root),
        "source_ids": sorted(sources),
        "assets": len(asset_files(root)),
    }
    if (root / "project.json").is_file():
        result.update(load_project(root).status_report())
    elif not sources:
        raise ValueError(
            "未识别项目。请指向包含 project.json 或 extracted/ 的具体项目目录。"
        )
    if (root / SOURCE_MAP).is_file():
        source = read_json(root / SOURCE_MAP)
        result.update({key: value for key, value in source.items() if key != "anchors"})
        result["first_anchor"] = next(iter(source["anchors"]))
    if root.parent.name == "project":
        result["packs"] = str(packs_directory(ENGINE, root))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="利用 DeepTutor 阅读缓存建立个人精读项目。"
    )
    commands = parser.add_subparsers(dest="action", required=True)
    for name, label in (
        ("ingest", "按原生章节与物理页建库"),
        ("run", "建库并提取原句、检查和生成报告"),
        ("status", "查看新旧项目状态"),
        ("check", "检查项目并写入质量报告"),
        ("locate", "按段落锚点核对阅读原文"),
    ):
        sub = commands.add_parser(name, help=label)
        building = name in {"ingest", "run"}
        sub.add_argument(
            "--project", type=Path, required=not building, help="具体的个人项目路径"
        )
        if building:
            sub.add_argument("material_id", help="DeepTutor 阅读资料 ID")
        if name == "locate":
            sub.add_argument("ref", help="段落锚点，例如 S001#C001-P0001")
        if name == "check":
            sub.add_argument("--profile", choices=PROFILES, default="standard")
    args = parser.parse_args()
    root = args.project.expanduser().resolve() if args.project else None
    if args.action in {"check", "status"}:
        result = status(root)
        if args.action == "check":
            with FileLock(str(root) + ".lock", timeout=30):
                if not (root / SOURCE_MAP).exists():
                    checker = ENGINE / "funnelread/toolchain/export/run_checks.py"
                    return subprocess.call(
                        [
                            sys.executable,
                            str(checker),
                            "--results-dir",
                            str(root),
                            "--profile",
                            args.profile,
                            "--skip-regression",
                            "--fast",
                            "--history-keep",
                            "0",
                        ]
                    )
                project = load_project(root)
                verify(project, read_json(root / SOURCE_MAP))
                result = check_native(project, args.profile)
    else:
        os.environ.setdefault("DEEPTUTOR_HOME", str(ROOT))
        from deeptutor.reading.store import ReadingStore
        from deeptutor.runtime.home import get_runtime_data_root

        store = ReadingStore()
        if args.action == "locate":
            result = locate(store, load_project(root), args.ref)
        else:
            source, html = snapshot(store, args.material_id)
            if not root:
                key = digest(json.dumps(source, sort_keys=True))[:12]
                folder = f"{source['material_id']}-r{source['revision']}-{key}"
                root = get_runtime_data_root() / "close_reading" / "project" / folder
            root.parent.mkdir(parents=True, exist_ok=True)
            with FileLock(str(root) + ".lock", timeout=30):
                project, reused = ingest(root, source, html)
                outcome = {}
                if args.action == "run":
                    outcome = run(project)
                    if outcome["ok"]:
                        outcome.update(project_studies(store, project, source))
                result = status(root)
                result["project_reused"] = reused
                result.update(outcome)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (
        ImportError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        PreparationError,
    ) as exc:
        sys.exit(f"精读项目操作失败。{exc}")
