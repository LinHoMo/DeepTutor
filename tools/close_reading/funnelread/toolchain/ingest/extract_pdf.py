#!/usr/bin/env python3
"""Extract a PDF into page-marked Markdown and a machine-readable provenance report.

为什么需要这个脚本：在此之前，"PDF → 正文层"这一步依赖执行环境或模型临场发挥，
`manifest.json` 里只留下 `{"encoding": "utf-8"}`。换台机器、换个人跑同一本扫描书，
正文层可能完全不同，而所有 `Sxxx#Cxxx-Pxxxx` 引用都建立在这一层上。

四种后端：
- `text`：走 PDF 文本层（pdftotext），适合电子版 PDF。
- `ocr`：渲染页面后跑 tesseract，适合扫描件（需要 tesseract 与语言包）。
- `docling`：走 Docling 的版面模型（标题/表格/阅读序），按条目自带的页码归页，适合有版式的扫描件与表格较多的报告。
- `vision`：不转换，只登记"正文层由视觉转录产生"，供无法安装 OCR 引擎时留下可审计口径。

`auto` 先试文本层，若每页中位字符数过低（判断为扫描件）则回退到 OCR；两者都不可用时
以退出码 2 结束，并明确告诉使用者该走视觉转录或 docling。`docling` 只在显式指定时启用，
因为它是重依赖（模型权重需首次下载），不应让 `auto` 悄悄替用户决定。

失败一律不写正文：OCR 引擎报错、缺语言包、渲染失败直接以非零码结束且不落任何产物；
产出全空（或扫描件却指定 text）时只写 provenance 并标 `usable: false`，以退出码 2 结束，
绝不把空页标记当正文层登记成 backend=ocr。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.reports import write_json  # noqa: E402  报告写入带历史副本

SCANNED_CHARS_PER_PAGE = 40
FORM_FEED = chr(12)
PAGE_NUMBER_LINE = re.compile(r"^[\s\-—–_]*\d{1,4}[\s\-—–_]*$")
DIGITS = re.compile(r"\d+")
OCR_IMAGE_RE = re.compile(r"^page-\d+\.png$")


def utf8_env() -> Dict[str, str]:
    """子进程统一用 UTF-8 输出；父进程必须同样显式按 UTF-8 解码。

    只设 PYTHONIOENCODING 而不给 subprocess.run 传 encoding，父进程仍按 locale
    （中文 Windows 是 GBK）解码子进程的 UTF-8 输出，会在读取线程里抛
    UnicodeDecodeError 并把 stdout 置成 None。
    """
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def run_utf8(command: List[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=utf8_env(), **kwargs
    )


def tool_version(command: str) -> str:
    try:
        result = run_utf8([command, "-v"], timeout=15)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    first = ((result.stdout or "") + (result.stderr or "")).strip().splitlines()
    return first[0].strip() if first else "unknown"


def parse_range(spec: Optional[str], total: Optional[int]) -> Tuple[int, int]:
    if not spec:
        if not total:
            raise SystemExit("无法确定 PDF 页数（pdftotext 不可读），请用 --pages N 或 --pages A-B 指定范围。")
        return 1, total
    match = re.match(r"^(\d+)(?:-(\d+))?$", spec.strip())
    if not match:
        raise SystemExit(f"--pages 只接受 'N' 或 'A-B'，收到：{spec}")
    start = int(match.group(1))
    end = int(match.group(2) or start)
    start = max(1, start)
    return start, (min(total, end) if total else end)


def normalize_line(line: str) -> str:
    return re.sub(r"\s+", " ", DIGITS.sub("#", line)).strip()


def strip_repeating_lines(pages: List[str]) -> List[str]:
    """删除跨页重复出现的页眉/页脚行与纯页码行。

    只处理每页首尾各 3 行，避免误删正文里重复的短句。
    """
    zone = 3
    counters: Dict[str, int] = {}
    for text in pages:
        lines = text.splitlines()
        candidates = lines[:zone] + lines[-zone:]
        for line in candidates:
            key = normalize_line(line)
            if len(key) >= 2:
                counters[key] = counters.get(key, 0) + 1
    threshold = max(3, int(len(pages) * 0.3))
    repeated = {key for key, count in counters.items() if count >= threshold}

    cleaned: List[str] = []
    for text in pages:
        lines = text.splitlines()
        head_source = lines[:zone]
        tail_source = lines[-zone:]
        body = lines[zone:-zone] if len(lines) > zone * 2 else []
        head = [line for line in head_source if normalize_line(line) not in repeated and not PAGE_NUMBER_LINE.match(line)]
        tail = [line for line in tail_source if normalize_line(line) not in repeated and not PAGE_NUMBER_LINE.match(line)]
        cleaned.append("\n".join(head + body + tail).strip("\n"))
    return cleaned


def render_markdown(pages: List[str], first: int = 1) -> str:
    """页标记必须是 PDF 物理页号，不是"本段第几页"。

    `--pages 145-146` 曾经输出 `<!-- Page 1 -->`，下游按页回看原图就会看错页。
    """
    blocks: List[str] = []
    for offset, text in enumerate(pages):
        blocks.append(f"<!-- Page {first + offset} -->\n{text.strip()}\n")
    return "\n".join(blocks)


def dedupe_adjacent_blocks(pages: List[str], min_chars: int = 20) -> Tuple[List[str], int]:
    """删除相邻重复行（版面模型常把同一段吐两遍）。

    判定是"紧邻上一行、完全相同、且足够长"：中间隔了空行就不算相邻，
    短句重复（对白、口号）可能是有意的。段落数变化会让 `Sxxx#Cxxx-Pxxxx`
    漂移，所以宁可漏删也不误删。
    """
    removed = 0
    cleaned: List[str] = []
    for text in pages:
        kept: List[str] = []
        for line in text.split("\n"):
            stripped = line.strip()
            previous = kept[-1].strip() if kept else ""
            if stripped and len(stripped) >= min_chars and stripped == previous:
                removed += 1
                continue
            kept.append(line)
        cleaned.append("\n".join(kept))
    return cleaned, removed


def extract_text_layer(pdf: Path, first: int, last: int) -> List[str]:
    command = shutil.which("pdftotext")
    if not command:
        raise SystemExit("未找到 pdftotext（poppler）。请安装 poppler-utils，或改用 --backend ocr / vision。")
    try:
        result = run_utf8(
            [command, "-layout", "-enc", "UTF-8", "-f", str(first), "-l", str(last), str(pdf), "-"]
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"pdftotext 无法执行：{exc}") from exc
    if result.returncode != 0:
        raise SystemExit(f"pdftotext 失败：{(result.stderr or '').strip()[:400]}")
    pages = (result.stdout or "").split(FORM_FEED)
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages


def pdf_page_count(pdf: Path) -> Optional[int]:
    """用 pdfinfo 只读页数，避免为了数页数把整本书的文本层提取一遍。"""
    command = shutil.which("pdfinfo")
    if not command:
        return None
    try:
        result = run_utf8([command, str(pdf)])
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    match = re.search(r"^Pages:\s+(\d+)", (result.stdout or "") + (result.stderr or ""), re.M)
    return int(match.group(1)) if match else None


def tesseract_languages(tesseract: str, tessdata: Optional[Path]) -> Optional[List[str]]:
    """列出可用语言包；拿不到列表时返回 None（改由退出码与 stderr 判定）。"""
    command = [tesseract, "--list-langs"]
    if tessdata:
        command += ["--tessdata-dir", str(tessdata)]
    try:
        result = run_utf8(command)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    names = []
    for line in ((result.stdout or "") + (result.stderr or "")).splitlines():
        line = line.strip()
        # 语言名不含空格与冒号；表头行（"List of available languages ... :"）一律排除。
        if line and " " not in line and ":" not in line:
            names.append(line)
    return names or None


def clean_stale_ocr_images(work_dir: Path) -> int:
    """只删本脚本自己产出的 page-<数字>.png，不动用户放在同目录的其它文件。"""
    removed = 0
    for image in work_dir.glob("page-*.png"):
        if OCR_IMAGE_RE.match(image.name) and image.is_file():
            image.unlink()
            removed += 1
    return removed


def language_pack_hint(lang: str) -> str:
    return (
        f"缺语言包：--lang {lang} 需要对应的 .traineddata。"
        "安装中文包（Debian/Ubuntu：apt-get install tesseract-ocr-chi-sim；"
        "Windows：把 chi_sim.traineddata 放进 tesseract 的 tessdata 目录），"
        "或用 --tessdata-dir 指向包含它的目录，或改 --lang eng，"
        "或改用 --backend vision 并如实登记'正文层由视觉转录产生'。"
    )


def extract_ocr(pdf: Path, first: int, last: int, dpi: int, lang: str, tessdata: Optional[Path], work_dir: Path) -> List[str]:
    tesseract = shutil.which("tesseract")
    poppler = shutil.which("pdftoppm")
    if not tesseract or not poppler:
        missing = []
        if not poppler:
            missing.append("pdftoppm（poppler）")
        if not tesseract:
            missing.append("tesseract")
        raise SystemExit(f"OCR 后端缺少工具：{'、'.join(missing)}。可改用 --backend vision 走视觉转录并如实登记口径。")

    available = tesseract_languages(tesseract, tessdata)
    if available is not None:
        requested = [item for item in lang.split("+") if item]
        missing_langs = [item for item in requested if item not in available]
        if missing_langs:
            raise SystemExit(
                f"tesseract 缺少语言包：{'、'.join(missing_langs)}（已装：{'、'.join(available)}）。{language_pack_hint(lang)}"
            )

    work_dir.mkdir(parents=True, exist_ok=True)
    clean_stale_ocr_images(work_dir)
    prefix = work_dir / "page"
    try:
        rendered = run_utf8(
            [poppler, "-r", str(dpi), "-gray", "-png", "-f", str(first), "-l", str(last), str(pdf), str(prefix)]
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"pdftoppm 无法执行（{exc}）；检查 poppler 安装，或改用 --backend vision。") from exc
    if rendered.returncode != 0:
        raise SystemExit(
            f"pdftoppm 渲染失败（退出码 {rendered.returncode}，页 {first}-{last}，dpi={dpi}）："
            f"{(rendered.stderr or '').strip()[:400]}\n"
            "常见原因：PDF 加密/损坏、页范围超出实际页数、磁盘空间不足。"
            "修好再跑；不想装引擎就用 --backend vision 并如实登记口径。"
        )

    images = sorted(
        (path for path in work_dir.glob("page-*.png") if OCR_IMAGE_RE.match(path.name)),
        key=lambda path: path.name,
    )
    if not images:
        raise SystemExit(
            f"pdftoppm 没有产出任何页图（页 {first}-{last}）；"
            "检查页范围是否在 PDF 页数之内（pdfinfo 可看页数），或改用 --backend vision。"
        )
    pages: List[str] = []
    for image in images:
        command = [tesseract, str(image), "stdout", "-l", lang]
        if tessdata:
            command += ["--tessdata-dir", str(tessdata)]
        try:
            result = run_utf8(command)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SystemExit(f"tesseract 无法执行（{image.name}）：{exc}") from exc
        if result.returncode != 0:
            detail = (result.stderr or "").strip()
            hint = ""
            if "Failed loading language" in detail or "Error opening data file" in detail or "TESSDATA" in detail:
                hint = "\n" + language_pack_hint(lang)
            raise SystemExit(
                f"tesseract 失败（{image.name}，退出码 {result.returncode}）：{detail[:400]}{hint}\n"
                "OCR 失败不能当空正文写盘；修好再跑，或用 --backend vision 并如实登记口径。"
            )
        pages.append(result.stdout or "")
    return pages


def package_version(name: str) -> str:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:  # noqa: BLE001  版本拿不到不该阻断提取
        return "unknown"


def _item_label(item) -> str:
    label = getattr(item, "label", "")
    return str(getattr(label, "value", label)).lower()


def _item_page(item, default: int) -> int:
    for prov in getattr(item, "prov", None) or []:
        page_no = getattr(prov, "page_no", None)
        if page_no:
            return int(page_no)
    return default


def require_docling() -> None:
    """缺依赖时立刻报错，别等到读了半天页数才失败。"""
    try:
        import importlib.util

        available = importlib.util.find_spec("docling") is not None
    except (ImportError, ValueError):
        available = False
    if not available:
        raise SystemExit(
            "docling 后端不可用：当前环境未安装 docling。"
            "安装用 pip install docling；不想装重依赖就改用 --backend vision（逐页读图并登记口径）。"
        )


def normalize_docling_pages(pages: Dict[int, str], first: int, last: int) -> Tuple[Dict[int, str], str]:
    """docling 用 `page_range` 转换时，`prov.page_no` 会从 1 重新编号。

    若把它当绝对页号，`--pages 145-146` 会产出 `Page 1/2`，回看原图就错页。
    判定规则：请求范围不从 1 开始、且所有页号都落在 `1..范围长度` 内，视为相对编号并平移。
    """
    if not pages:
        return {}, "empty"
    span = last - first + 1
    low, high = min(pages), max(pages)
    if first > 1 and low >= 1 and high <= span:
        return {page + first - 1: text for page, text in pages.items()}, "relative_shifted"
    return dict(pages), "absolute"


def extract_docling(pdf: Path, first: int, last: int) -> Tuple[Dict[int, str], Dict[str, object]]:
    """走 Docling 版面模型：标题、表格、阅读序由模型给出，页码取自条目 provenance。"""
    try:
        from docling.document_converter import DocumentConverter
    except ImportError as exc:
        raise SystemExit(
            "docling 后端不可用：当前环境未安装 docling。"
            "安装用 pip install docling；不想装重依赖就改用 --backend vision（逐页读图并登记口径）。"
        ) from exc

    converter = DocumentConverter()
    try:
        result = converter.convert(str(pdf), page_range=(first, last))
    except TypeError:  # 旧版本不支持 page_range，退回整本转换后按页码过滤
        result = converter.convert(str(pdf))
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001  docling 的失败面很宽（模型、权重、内存、版面）
        raise SystemExit(
            f"docling 转换失败：{type(exc).__name__}: {str(exc)[:300]}\n"
            "最常见原因是首次运行需要从 Hugging Face 下载版面模型权重：离线或受限网络请先设置 HF_ENDPOINT 镜像、"
            "或把模型缓存预置到本地（DOCLING_ARTIFACTS_PATH），否则这一页都转不出来。"
            "不想处理这些依赖就用 --backend vision，并如实登记'正文层由视觉转录'。"
        ) from exc
    document = getattr(result, "document", None)
    if document is None or not hasattr(document, "iterate_items"):
        raise SystemExit("docling 返回的对象缺少 document.iterate_items，无法按页归集；请检查 docling 版本。")
    raw_pages, counters = docling_items_to_pages(document, 1, 10**9)
    pages, numbering = normalize_docling_pages(raw_pages, first, last)
    pages = {page: text for page, text in pages.items() if first <= page <= last}
    return pages, {**counters, "page_numbering": numbering}


def docling_items_to_pages(document, first: int, last: int) -> Tuple[Dict[int, str], Dict[str, int]]:
    """把 Docling 文档条目按自带页码归页，返回 {页号: Markdown 文本}。

    单独抽出来是为了让"归页 + 标题层级 + 表格导出"这三件容易出错的事
    可以在没有 docling 的机器上被测试覆盖。
    """
    chunks: Dict[int, List[str]] = {}
    counters = {"items": 0, "tables": 0, "pictures": 0, "unpaged": 0}
    for entry in document.iterate_items():
        item, level = (entry if isinstance(entry, tuple) else (entry, 1))
        label = _item_label(item)
        page_no = _item_page(item, 0)
        if not page_no:
            counters["unpaged"] += 1
            page_no = first
        if page_no < first or page_no > last:
            continue

        if label == "picture":
            counters["pictures"] += 1
            continue

        text = ""
        if label == "table":
            counters["tables"] += 1
            exporter = getattr(item, "export_to_markdown", None)
            if callable(exporter):
                try:
                    text = exporter() or ""
                except Exception:  # noqa: BLE001  单表格导出失败不应毁掉整页
                    text = ""
        if not text:
            text = (getattr(item, "text", "") or "").strip()

        if not text.strip():
            continue
        if label in {"section_header", "title"} or "heading" in label:
            depth = max(1, min(3, int(level or 1)))
            text = f"{'#' * depth} {text}"
        elif label.startswith("list"):
            text = f"- {text}"
        counters["items"] += 1
        chunks.setdefault(page_no, []).append(text)

    pages = {page: "\n\n".join(parts) for page, parts in sorted(chunks.items())}
    return pages, counters


def stats(pages: List[str]) -> Dict[str, object]:
    lengths = [len(text.strip()) for text in pages]
    if not lengths:
        return {"pages": 0, "chars": 0, "median_chars_per_page": 0, "pages_without_text": []}
    ordered = sorted(lengths)
    median = ordered[len(ordered) // 2]
    return {
        "pages": len(pages),
        "chars": sum(lengths),
        "median_chars_per_page": median,
        "pages_without_text": [index for index, length in enumerate(lengths, 1) if length == 0],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="输出的 Markdown 路径")
    parser.add_argument("--report", type=Path, required=True, help="provenance 报告 JSON")
    parser.add_argument("--backend", choices=["auto", "text", "ocr", "docling", "vision"], default="auto")
    parser.add_argument("--pages", help="只处理指定页，如 3 或 10-20")
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--lang", default="chi_sim+eng")
    parser.add_argument("--tessdata-dir", type=Path, default=None)
    parser.add_argument("--note", help="vision 口径下说明正文层是如何产生的")
    args = parser.parse_args()

    if not args.pdf.is_file():
        raise SystemExit(f"PDF 不存在：{args.pdf}")

    base = {
        "schema_version": "1.0",
        "input": args.pdf.name,
        "input_sha256": hashlib.sha256(args.pdf.read_bytes()).hexdigest().upper(),
        "input_bytes": args.pdf.stat().st_size,
        "pages_requested": args.pages or "all",
    }

    if args.backend == "vision":
        report = {
            **base,
            "backend": "vision",
            "tool": "model vision transcription",
            "params": {},
            "note": args.note or "正文层由模型逐页读图转录，非 OCR 引擎产出；不可逐位复现，但可逐页回看原图核对。",
        }
        write_json(args.report, report)
        print(f"登记 vision 口径 -> {args.report}（未生成 {args.output.name}）")
        return 0

    if args.backend == "docling":
        require_docling()

    text_layer_available = True
    text_pages: Optional[List[str]] = None
    total: Optional[int] = None
    if args.pages:
        # 指定页范围时只问页数，不把整本书的文本层提取一遍。
        total = pdf_page_count(args.pdf)
    try:
        if args.pages and total is not None:
            first, last = parse_range(args.pages, total)
            text_pages = extract_text_layer(args.pdf, first, last)
        else:
            # 没有 pdfinfo（或要整本）时提取一次，既作页数也作正文，避免重复提取。
            text_pages = extract_text_layer(args.pdf, 1, 10**6)
            total = len(text_pages)
            first, last = parse_range(args.pages, total)
            text_pages = text_pages[first - 1 : last]
    except SystemExit:
        text_layer_available = False
        text_pages = None
        first, last = parse_range(args.pages, total)

    if text_layer_available and text_pages is not None:
        text_stats = stats(text_pages)
    else:
        text_pages = [""] * (last - first + 1)
        text_stats = {"median_chars_per_page": 0}

    backend = args.backend
    if backend == "auto":
        if not text_layer_available:
            raise SystemExit("文本层不可读（pdftotext 失败或缺 poppler），无法判断是否为扫描件；请显式指定 --backend ocr / docling / vision。")
        backend = "ocr" if text_stats["median_chars_per_page"] < SCANNED_CHARS_PER_PAGE else "text"

    if backend == "text":
        pages = strip_repeating_lines(text_pages)
        engine = {"backend": "text", "tool": "pdftotext", "tool_version": tool_version("pdftotext"), "params": {"layout": True}}
    elif backend == "docling":
        docling_pages, counters = extract_docling(args.pdf, first, last)
        pages = strip_repeating_lines([docling_pages.get(page, "") for page in range(first, last + 1)])
        pages, deduped = dedupe_adjacent_blocks(pages)
        engine = {
            "backend": "docling",
            "tool": "docling",
            "tool_version": package_version("docling"),
            "params": {"page_range": [first, last], "markdown_source": "document.iterate_items", "deduped_blocks": deduped, **counters},
        }
    else:
        pages = extract_ocr(args.pdf, first, last, args.dpi, args.lang, args.tessdata_dir, args.output.parent / "_ocr_pages")
        pages = strip_repeating_lines(pages)
        engine = {
            "backend": "ocr",
            "tool": "tesseract",
            "tool_version": tool_version("tesseract"),
            "params": {"dpi": args.dpi, "lang": args.lang, "tessdata_dir": str(args.tessdata_dir) if args.tessdata_dir else ""},
            "poppler_version": tool_version("pdftoppm"),
        }

    output = render_markdown(pages, first)
    page_stats = stats(pages)
    report = {
        **base,
        **engine,
        "page_range": [first, last],
        "pages_total": total if total is not None else "unknown",
        **page_stats,
        "text_layer_median_chars": text_stats["median_chars_per_page"],
        "scan_detected": text_stats["median_chars_per_page"] < SCANNED_CHARS_PER_PAGE,
    }

    # 先判定再写盘：不可用的正文不落盘，避免下游把半成品当正文层。
    unusable = ""
    if backend == "text" and report["scan_detected"]:
        unusable = "文本层几乎为空（判断为扫描件），当前结果不可用；请改用 --backend ocr 或 --backend vision。"
    elif backend in {"ocr", "docling"} and page_stats["chars"] == 0:
        unusable = (
            f"{backend} 后端一个字都没产出（{len(pages)} 页全空），不能把空页标记当正文层；"
            "检查页范围/语言包/模型权重，或改用 --backend vision 并如实登记口径。"
        )
    if unusable:
        print(f"未写出正文：{unusable}")
        if args.output.exists():
            print(f"注意：{args.output} 是此前运行留下的文件，本次未更新，不要当本次结果使用。")
        write_json(args.report, {**report, "usable": False})
        print(f"失败详情已登记 -> {args.report}")
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(output, encoding="utf-8", newline="\n")
    write_json(args.report, report)

    print(f"backend={report['backend']} pages={first}-{last}/{report['pages_total']} chars={page_stats['chars']} -> {args.output}")
    print(f"provenance -> {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
