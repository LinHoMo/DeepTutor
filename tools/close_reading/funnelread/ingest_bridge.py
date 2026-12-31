"""摄取桥接：把 PDF/EPUB/HTML/OCR 产物接进阅读会话。

摄取本身不重写——pdftotext / tesseract / docling 的价值在外部二进制与模型，
不在 Python 壳。桥接做两件事：

1. 调 toolchain 摄取器产出 ``content.md``（+ manifest/quality）；
2. 把产物放进 ``extracted/<sid>/``，交给会话从**权威标记**接管。

这样扫描书与纯文本走同一条阅读路径，会话不需要知道输入是 PDF 还是 Markdown。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from funnelread.projections._bridge import TOOLCHAIN, run_renderer
from funnelread.projects.personal import PersonalProject

EXTRACTOR = TOOLCHAIN / "ingest" / "extract_pdf.py"

SUPPORTED_SUFFIXES = {".pdf", ".epub", ".html", ".htm", ".txt", ".md", ".markdown"}


def ingest(project: PersonalProject, source_id: str, path: str | Path, *,
           title: str = "", backend: str = "auto", pages: Optional[str] = None) -> Dict:
    """把一份材料摄取进项目，返回 ``{source_id, extracted_dir, backend, chapters}``。

    纯文本/Markdown 不需要外部二进制，直接走内核定界；PDF 走 toolchain 摄取器。
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的输入类型: {suffix}（支持 {sorted(SUPPORTED_SUFFIXES)}）")
    record = project.add_source(path, source_id)

    if suffix in {".md", ".markdown", ".txt"}:
        return _ingest_text(project, source_id, path, title or path.stem, record)

    # PDF / EPUB / HTML：交给 toolchain 摄取器出正文层
    if not EXTRACTOR.exists():
        raise FileNotFoundError(f"PDF extractor not found: {EXTRACTOR}")
    work = project.path("sources", ".ingest", source_id)
    work.mkdir(parents=True, exist_ok=True)
    raw = work / "content.raw.md"
    report = work / "extract.json"
    args = ["--output", str(raw), "--report", str(report), "--backend", backend]
    if pages:
        args += ["--pages", pages]
    proc = run_renderer(EXTRACTOR, [str(path), *args])
    if proc.returncode != 0 or not raw.exists():
        raise RuntimeError(f"ingestion failed: {proc.stderr or proc.stdout}")
    return _ingest_text(project, source_id, raw, title or path.stem, record,
                        original=path, report_path=report)


def _ingest_text(project: PersonalProject, source_id: str, text_path: Path, title: str,
                 record: Dict, *, original: Optional[Path] = None,
                 report_path: Optional[Path] = None) -> Dict:
    """把一份已解码的正文定界进 ``extracted/<sid>/``（权威标记由此产生）。"""
    from funnelread.core.prepare import parse_text, write_extracted
    from funnelread.core.store import sha256_file

    text = text_path.read_text(encoding="utf-8")
    book = parse_text(text, title, source_id)
    out_dir = project.extracted_dir(source_id)
    write_extracted(book, out_dir,
                    source_sha256=sha256_file(original or text_path),
                    source_name=(original or text_path).name,
                    source_bytes=(original or text_path).stat().st_size,
                    backend="text" if original is None else "pdf")
    result = {
        "source_id": source_id,
        "title": title,
        "extracted_dir": out_dir.relative_to(project.root).as_posix(),
        "chapters": len(book.chapters),
        "paragraphs": book.paragraph_count(),
        "warnings": list(book.warnings),
        "source": record,
    }
    if report_path and report_path.exists():
        result["extraction_report"] = report_path.relative_to(project.root).as_posix()
        try:
            result["provenance"] = json.loads(report_path.read_text(encoding="utf-8")).get("backend")
        except json.JSONDecodeError:
            pass
    return result
