"""按页分块、可断点续跑的 PDF 提取驱动。

为什么需要：docling / vision 处理整本扫描书要几十分钟，中途失败一次就得从头再来。
本脚本把书按 `--chunk-pages` 切成若干页段，每段单独调用 `extract_pdf.py` 并落盘：

    <workdir>/parts/p0023-0042.md
    <workdir>/parts/p0023-0042.json          # extract_pdf.py 写的 provenance
    <workdir>/parts/p0023-0042.part.json     # 本脚本写的参数指纹

重跑时已存在、非空、且**参数指纹一致**的段才跳过。指纹 = PDF sha256 + backend +
OCR 参数（dpi/语言/tessdata）+ 页范围；PDF 换了、后端换了、参数换了、分段边界换了，
都会重新提取，不会拿旧结果冒充本次结果。最后只拼接**本次规划的分段**（不是目录里
所有 `p*-*.md`），按页序拼成一份带 `<!-- Page N -->` 的完整 Markdown。
拼接不做任何改写，缺页只报告、不补内容。

用法：
    HF_ENDPOINT=https://hf-mirror.com python scripts/ingest/extract_pdf_resumable.py book.pdf \
        --workdir _extract --output content.raw.md --report extract.json \
        --backend docling --chunk-pages 20

    # 只跑前 N 段（冒烟测试）
    ... --max-chunks 1
    # 忽略已有结果全部重跑
    ... --force
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PAGE_COUNT_RE = re.compile(r"^Pages:\s+(\d+)", re.M)


def utf8_env() -> Dict[str, str]:
    """子进程按 UTF-8 输出；父进程也必须显式按 UTF-8 解码（中文 Windows 默认 GBK）。"""
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def run_utf8(command: Sequence[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(command), capture_output=True, text=True, encoding="utf-8", errors="replace", env=utf8_env(), **kwargs
    )


def page_count(pdf: Path) -> int:
    try:
        result = run_utf8(["pdfinfo", str(pdf)])
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"无法读取页数（需要 poppler 的 pdfinfo）：{exc}") from exc
    if result.returncode != 0:
        raise SystemExit(
            f"无法读取页数（pdfinfo 退出码 {result.returncode}）：{(result.stderr or '').strip()[:300]}"
        )
    text = (result.stdout or "") + (result.stderr or "")
    match = PAGE_COUNT_RE.search(text)
    if not match:
        raise SystemExit("pdfinfo 输出里没有 Pages 字段")
    return int(match.group(1))


def file_sha256(pdf: Path) -> str:
    """唯一实现：lib.asset_metrics -> funnelread.core.store（大写、流式）。"""
    import sys
    for _parent in Path(__file__).resolve().parents:
        if (_parent / "lib" / "asset_metrics.py").is_file():
            if str(_parent) not in sys.path:
                sys.path.insert(0, str(_parent))
            break
    from lib.asset_metrics import sha256_file
    return sha256_file(pdf)


def ranges(total: int, chunk: int) -> List[Tuple[int, int]]:
    return [(start, min(start + chunk - 1, total)) for start in range(1, total + 1, chunk)]


def part_paths(workdir: Path, start: int, end: int) -> Tuple[Path, Path]:
    parts = workdir / "parts"
    return parts / f"p{start:04d}-{end:04d}.md", parts / f"p{start:04d}-{end:04d}.json"


def meta_path(workdir: Path, start: int, end: int) -> Path:
    """分段参数指纹的旁路文件；与 extract_pdf.py 的 provenance JSON 分开存。"""
    return workdir / "parts" / f"p{start:04d}-{end:04d}.part.json"


def part_fingerprint(pdf_sha256: str, backend: str, start: int, end: int, params: Dict) -> str:
    payload = {
        "pdf_sha256": pdf_sha256,
        "backend": backend,
        "pages": [start, end],
        "dpi": params.get("dpi"),
        "lang": params.get("lang"),
        "tessdata_dir": params.get("tessdata_dir") or "",
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def part_is_current(workdir: Path, start: int, end: int, expected: str) -> Tuple[bool, str]:
    """续跑判定：文件存在且非空还不够，参数指纹必须一致。"""
    md_path, _ = part_paths(workdir, start, end)
    if not md_path.exists() or md_path.stat().st_size == 0:
        return False, "缺失或为空"
    meta = meta_path(workdir, start, end)
    if not meta.is_file():
        return False, "没有参数指纹（旧版分段，无法确认参数一致）"
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "参数指纹不可读"
    if data.get("fingerprint") != expected:
        return False, "参数指纹不匹配（PDF/后端/OCR 参数/页范围已变）"
    return True, ""


def run_part(
    pdf: Path,
    workdir: Path,
    start: int,
    end: int,
    backend: str,
    extra: Sequence[str],
    fingerprint: Optional[str] = None,
    params: Optional[Dict] = None,
) -> Dict:
    md_path, report_path = part_paths(workdir, start, end)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        str(Path(__file__).resolve().parent / "extract_pdf.py"),
        str(pdf),
        "--output",
        str(md_path),
        "--report",
        str(report_path),
        "--backend",
        backend,
        "--pages",
        f"{start}-{end}",
        *extra,
    ]
    env = utf8_env()
    if backend == "docling" and not env.get("HF_ENDPOINT"):
        env["HF_ENDPOINT"] = "https://hf-mirror.com"
    completed = subprocess.run(
        command, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    ok = completed.returncode == 0 and md_path.exists() and md_path.stat().st_size > 0
    if ok and fingerprint:
        meta_path(workdir, start, end).write_text(
            json.dumps({"fingerprint": fingerprint, "params": params or {}}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    if not ok:
        # 失败段不留半成品：下次续跑必须重提取，而不是把残留文件当已完成。
        for stale in (md_path, meta_path(workdir, start, end)):
            if stale.exists():
                stale.unlink()
    return {
        "pages": f"{start}-{end}",
        "status": "completed" if ok else "failed",
        "returncode": completed.returncode,
        "output": str(md_path),
        "chars": md_path.stat().st_size if ok else 0,
        "stderr_tail": (completed.stderr or "").strip().splitlines()[-3:],
    }


def assemble(
    workdir: Path,
    output: Path,
    first: int,
    last: int,
    page_ranges: Optional[Sequence[Tuple[int, int]]] = None,
) -> Dict:
    """拼接分段。

    给了 page_ranges 就只取这些分段：换 --chunk-pages / --pages 重跑时，目录里
    上一次规划的 `p*-*.md` 不会被混进来（否则同一页会出现两遍）。
    不给 page_ranges 时退回"目录里所有分段"的旧行为，供单独调用与旧产物排查。
    """
    if page_ranges is None:
        parts = sorted((workdir / "parts").glob("p*-*.md"))
    else:
        parts = [part_paths(workdir, start, end)[0] for start, end in page_ranges]
    text_parts: List[str] = []
    pages_found: List[int] = []
    for path in parts:
        if not path.is_file():
            continue
        body = path.read_text(encoding="utf-8").strip("\n")
        if body:
            text_parts.append(body)
            pages_found.extend(int(item) for item in re.findall(r"<!--\s*Page\s+(\d+)\s*-->", body))
    output.parent.mkdir(parents=True, exist_ok=True)
    text = "\n\n".join(text_parts).rstrip() + "\n"
    output.write_text(text, encoding="utf-8", newline="\n")
    # 缺页只在本次处理范围内判定：只跑 23-25 时，1-22 不叫"缺页"
    missing = [page for page in range(first, last + 1) if page not in set(pages_found)]
    return {
        "output": str(output),
        "parts_planned": len(parts),
        "parts_used": len(text_parts),
        "pages_with_markers": len({page for page in pages_found if first <= page <= last}),
        "missing_pages": missing,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="分块可续跑的 PDF 提取")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--workdir", type=Path, required=True, help="分段产物目录（可重复使用）")
    parser.add_argument("--output", type=Path, required=True, help="拼接后的 Markdown")
    parser.add_argument("--report", type=Path, required=True, help="续跑报告 JSON")
    parser.add_argument("--backend", default="docling", choices=["text", "ocr", "docling", "vision"])
    parser.add_argument("--chunk-pages", type=int, default=20)
    parser.add_argument("--max-chunks", type=int, help="只处理前 N 段，用于冒烟测试")
    parser.add_argument("--force", action="store_true", help="忽略已有分段，全部重跑")
    parser.add_argument("--pages", help="只处理指定页范围，如 23-42；默认全书")
    parser.add_argument("--dpi", type=int, default=200, help="OCR 渲染分辨率（进参数指纹）")
    parser.add_argument("--lang", default="chi_sim+eng", help="OCR 语言包（进参数指纹）")
    parser.add_argument("--tessdata-dir", type=Path, default=None, help="OCR 语言包目录（进参数指纹）")
    args = parser.parse_args(argv)

    total = page_count(args.pdf)
    first_page, last_page = 1, total
    if args.pages:
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", args.pages.strip())
        if not match:
            raise SystemExit("--pages 需要形如 23 或 23-42")
        first_page = int(match.group(1))
        last_page = int(match.group(2) or first_page)
        page_ranges = [(start, min(start + args.chunk_pages - 1, last_page)) for start in range(first_page, last_page + 1, args.chunk_pages)]
    else:
        page_ranges = ranges(total, args.chunk_pages)
    planned_ranges = list(page_ranges)
    if args.max_chunks:
        page_ranges = page_ranges[: args.max_chunks]

    # dpi/语言只影响 OCR 产物；其它后端不把它们计入指纹，免得无谓重跑。
    params: Dict = {}
    extra: List[str] = []
    if args.backend == "ocr":
        params = {
            "dpi": args.dpi,
            "lang": args.lang,
            "tessdata_dir": str(args.tessdata_dir) if args.tessdata_dir else "",
        }
        extra = ["--dpi", str(args.dpi), "--lang", args.lang]
        if args.tessdata_dir:
            extra += ["--tessdata-dir", str(args.tessdata_dir)]
    pdf_sha256 = file_sha256(args.pdf)

    chunks: List[Dict] = []
    for start, end in page_ranges:
        md_path, _ = part_paths(args.workdir, start, end)
        fingerprint = part_fingerprint(pdf_sha256, args.backend, start, end, params)
        current, reason = part_is_current(args.workdir, start, end, fingerprint)
        if not args.force and current:
            chunks.append({"pages": f"{start}-{end}", "status": "skipped", "output": str(md_path)})
            print(f"  跳过 {start}-{end}（已有 {md_path.name}，参数指纹一致）")
            continue
        if not args.force and md_path.exists():
            print(f"  重提取 {start}-{end}：{reason}")
        else:
            print(f"  提取 {start}-{end} ...")
        chunks.append(run_part(args.pdf, args.workdir, start, end, args.backend, extra, fingerprint, params))
        if chunks[-1]["status"] == "failed":
            print(f"  失败 {start}-{end}: {chunks[-1]['stderr_tail']}")

    assembled = assemble(args.workdir, args.output, first_page, last_page, planned_ranges)
    report = {
        "pdf": str(args.pdf),
        "pdf_sha256": pdf_sha256,
        "backend": args.backend,
        "params": params,
        "chunk_pages": args.chunk_pages,
        "total_pages": total,
        "scope": f"{first_page}-{last_page}",
        "chunks": chunks,
        "completed": sum(1 for item in chunks if item["status"] == "completed"),
        "skipped": sum(1 for item in chunks if item["status"] == "skipped"),
        "failed": sum(1 for item in chunks if item["status"] == "failed"),
        "assembled": assembled,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    print(
        f"completed={report['completed']} skipped={report['skipped']} failed={report['failed']} "
        f"pages={assembled['pages_with_markers']}/{total} missing={len(assembled['missing_pages'])}"
    )
    print(f"-> {args.output} | {args.report}")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
