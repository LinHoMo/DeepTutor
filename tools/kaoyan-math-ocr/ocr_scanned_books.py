# -*- coding: utf-8 -*-
"""OCR the scanned (image-only) PDFs of the kaoyan-math KB.

Pipeline per book: PyMuPDF page render (2.5x) -> Windows.Media.Ocr (zh-Hans-CN) -> normalized markdown.
"""
import json
import os
import re
import tempfile
import subprocess
import sys
import time
from pathlib import Path

import pymupdf

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/source_materials/kaoyan-math"
INDEXED = ROOT / "data/knowledge_bases/kaoyan-math/raw"
OUT = ROOT / "tmp/pdfs"
PS1 = ROOT / "tools/winocr_pages.ps1"
STATUS = OUT / "ocr_progress.json"
CJK = r"\u4e00-\u9fff"


def find_scanned():
    scanned = []
    for pdf in RAW.rglob("*.pdf"):
        with pymupdf.open(pdf) as doc:
            if not any(re.search(f"[{CJK}]", p.get_text()) for p in doc):
                scanned.append((len(doc), pdf))
    return sorted(scanned)


def save_status(state):
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATUS)


def normalize_page(t: str) -> str:
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t\u3000]+", " ", t)
    # drop spaces around fullwidth (CJK) punctuation
    t = re.sub(r"[ \t]*([，。、；：！？（）《》“”‘’【】])[ \t]*", r"\1", t)
    # collapse spaces between CJK characters (iterate because regex lookarounds overlap)
    prev = None
    while prev != t:
        prev = t
        t = re.sub(rf"(?<=[{CJK}]) +(?=[{CJK}])", "", t)
    return t.strip()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    scanned = find_scanned()
    state = {}
    if STATUS.exists():
        try:
            state = json.loads(STATUS.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    state["started_at"] = state.get("started_at") or time.strftime("%Y-%m-%d %H:%M:%S")
    state["total_books"] = len(scanned)
    state["engine"] = "Windows.Media.Ocr zh-Hans-CN + PyMuPDF 2.0x JPEG(q90) render"
    state["books"] = state.get("books", {})
    print(f"[{time.strftime('%H:%M:%S')}] scanned books: {len(scanned)}", flush=True)

    for pages, src in scanned:
        name = src.name
        dest = OUT / (src.stem + "（OCR文字版）.md")
        if any(p.is_file() and p.read_text('utf8').count('<!-- page ') == pages
               for p in (dest, INDEXED / dest.name)):
            print(f"skip done: {name}", flush=True)
            continue
        meta = {"pages": pages, "status": "running", "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        state["books"][name] = meta
        save_status(state)
        t0 = time.time()
        print(f"[{time.strftime('%H:%M:%S')}] START {name} ({pages}p)", flush=True)
        temp = tempfile.TemporaryDirectory(dir=OUT)
        tmpdir = Path(temp.name)
        try:
            doc = pymupdf.open(str(src))
            n = doc.page_count
            t_render = time.time()
            for i in range(n):
                pix = doc.load_page(i).get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
                pix.pil_save(str(tmpdir / f"page-{i + 1:04d}.jpg"), format="JPEG", quality=90)
                if (i + 1) % 50 == 0:
                    print(f"  rendered {i + 1}/{n} ({time.time() - t_render:.1f}s)", flush=True)
            doc.close()
            meta["render_seconds"] = round(time.time() - t_render, 1)
            print(f"  render done {n}p in {meta['render_seconds']}s; OCR...", flush=True)
            t_ocr = time.time()
            cp = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(PS1), "-InputDir", str(tmpdir), "-LanguageTag", "zh-Hans-CN"],
                capture_output=True, text=True, timeout=2400,
            )
            meta["ocr_seconds"] = round(time.time() - t_ocr, 1)
            if cp.returncode != 0:
                raise RuntimeError(f"powershell OCR failed rc={cp.returncode}: {(cp.stderr or cp.stdout)[-400:]}")
            texts = []
            for i in range(1, n + 1):
                tf = tmpdir / f"page-{i:04d}.txt"
                if not tf.exists():
                    texts.append("")
                    continue
                raw = tf.read_text(encoding="utf-8", errors="replace")
                texts.append(normalize_page(raw))
            total_chars = sum(len(t) for t in texts)
            if total_chars < max(200, n * 8):
                raise RuntimeError(f"OCR text too short: {total_chars} chars over {n} pages")
            stem = Path(name).stem
            parts = [
                f"# {stem}（OCR 文字版）",
                "",
                "> 原书为扫描件，本文件由 Windows OCR（zh-Hans-CN）逐页识别，仅用于全文检索；公式与符号可能有误，精确内容以原始 PDF 为准。",
                "",
            ]
            empty_pages = 0
            for i, t in enumerate(texts, 1):
                if not t:
                    empty_pages += 1
                parts.append(f"<!-- page {i} -->")
                parts.append(t if t else "（本页 OCR 未识别出文字）")
                parts.append("")
            text = "\n".join(parts)
            dest.write_text(text, encoding="utf-8")
            meta.update(status="done", finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                        seconds=round(time.time() - t0, 1), pages_ocr=n, empty_pages=empty_pages,
                        chars=total_chars, output=dest.name, output_mb=round(dest.stat().st_size / 1048576, 2))
            print(f"[{time.strftime('%H:%M:%S')}] DONE  {name} pages={n} chars={total_chars} empty_pages={empty_pages} in {meta['seconds']}s -> {dest.name}", flush=True)
        except Exception as exc:
            meta.update(status="failed", finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                        seconds=round(time.time() - t0, 1), error=repr(exc)[:800])
            print(f"[{time.strftime('%H:%M:%S')}] FAIL  {name}: {exc!r}", flush=True)
        finally:
            temp.cleanup()
        state["books"][name] = meta
        done_n = sum(1 for v in state["books"].values() if v.get("status") == "done")
        state["done_books"] = done_n
        state["failed_books"] = sum(1 for v in state["books"].values() if v.get("status") == "failed")
        save_status(state)

    state["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    state["done_books"] = sum(1 for v in state["books"].values() if v.get("status") == "done")
    state["failed_books"] = sum(1 for v in state["books"].values() if v.get("status") == "failed")
    save_status(state)
    print(f"[{time.strftime('%H:%M:%S')}] ALL FINISHED done={state['done_books']} failed={state['failed_books']}", flush=True)


if __name__ == "__main__":
    main()
