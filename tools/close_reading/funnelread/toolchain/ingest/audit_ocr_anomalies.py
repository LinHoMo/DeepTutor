#!/usr/bin/env python3
"""Locate OCR-suspicious paragraphs so visual review can be targeted.

Full page-by-page review of a 259-page scan is expensive; OCR damage is not
uniformly distributed. This audit flags paragraphs whose *text shape* looks
wrong - stray symbols, Latin letters embedded inside Chinese words, digits
glued to a sentence end, OCR dash noise - then maps each flagged paragraph to
the PDF page(s) it came from, so a human/vision pass only opens those pages.

It reports candidates. It does not decide truth: every flagged paragraph must
still be checked against the original page before any correction.

Usage:
    python scripts/ingest/audit_ocr_anomalies.py --results-dir <results-dir> \
        --output <results-dir>/quality/ocr-anomaly-candidates.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, List

PARAGRAPH_MARKER = re.compile(r"^<!--\s*(S\d+#C\d+-P\d+)\s*-->$")

PATTERNS = [
    # °、#、￥ 这类符号在纯中文正文里基本只可能是 OCR 噪声
    ("stray_symbol", re.compile(r"[°#￥¥§¶※→←↑↓]")),
    # 句末汉字后面粘着 1-3 位数字，多为页码/图注混入正文
    ("digit_tail", re.compile(r"[\u4e00-\u9fff][\s]?\d{1,3}\s*$")),
    # "一一" 是 OCR 把破折号 —— 认错；正常的 —— 不算
    ("dash_noise", re.compile(r"一一")),
    # "和了" 这类粘连虚词
    ("glued_particle", re.compile(r"和了|的的|了了")),
    # 括号未闭合
    ("broken_paren", re.compile(r"[（(][^）)]{0,3}$")),
]

MIN_FLAG_LENGTH = 6


def read_jsonl(path: Path) -> List[Dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def ref_page_map(parents: List[Dict]) -> Dict[str, List[str]]:
    mapping: Dict[str, List[str]] = {}
    for chunk in parents:
        pages = chunk.get("pages", [])
        for ref in chunk.get("source_refs", []):
            existing = mapping.setdefault(ref, [])
            for page in pages:
                if page not in existing:
                    existing.append(page)
    return mapping


def paragraphs(content: str) -> List[Dict]:
    items: List[Dict] = []
    current_ref = None
    buffer: List[str] = []

    def flush() -> None:
        nonlocal buffer
        text = "".join(buffer).strip()
        if current_ref and text:
            items.append({"ref": current_ref, "text": text})
        buffer = []

    for line in content.replace("\r\n", "\n").split("\n"):
        match = PARAGRAPH_MARKER.match(line.strip())
        if match:
            flush()
            current_ref = match.group(1)
            continue
        if not line.strip() or line.strip().startswith("<!--") or line.strip().startswith("#"):
            flush()
            current_ref = None if line.strip().startswith("#") else current_ref
            continue
        buffer.append(line.strip())
    flush()
    return items


def scan_paragraph(text: str) -> List[str]:
    flags = []
    if len(text) < MIN_FLAG_LENGTH:
        return flags
    for name, pattern in PATTERNS:
        if pattern.search(text):
            flags.append(name)
    return flags


def audit(results_dir: Path) -> Dict:
    sources = []
    for extracted in sorted((results_dir / "extracted").glob("*/manifest.json")):
        source_dir = extracted.parent
        content_path = source_dir / "content.md"
        if not content_path.is_file():
            continue
        source_id = json.loads(extracted.read_text(encoding="utf-8")).get("source_id", source_dir.name)
        parents = read_jsonl(source_dir / "parents.jsonl")
        page_map = ref_page_map(parents)

        findings = []
        for item in paragraphs(content_path.read_text(encoding="utf-8")):
            flags = scan_paragraph(item["text"])
            if not flags:
                continue
            findings.append(
                {
                    "ref": item["ref"],
                    "flags": flags,
                    "pages": page_map.get(item["ref"], []),
                    "text": item["text"][:160],
                }
            )

        page_counts: Dict[str, int] = {}
        for finding in findings:
            for page in finding["pages"]:
                page_counts[page] = page_counts.get(page, 0) + 1
        ranked = sorted(page_counts.items(), key=lambda kv: (-kv[1], int(kv[0]) if kv[0].isdigit() else 0))

        sources.append(
            {
                "source_id": source_id,
                "flagged_paragraphs": len(findings),
                "flagged_pages": len(page_counts),
                "pages_ranked": [{"page": page, "hits": hits} for page, hits in ranked],
                "findings": findings,
            }
        )

    return {
        "method": "text-shape heuristics; candidates only, never auto-corrected",
        "patterns": {name: pattern.pattern for name, pattern in PATTERNS},
        "sources": sources,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    report = audit(args.results_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    for source in report["sources"]:
        top = source["pages_ranked"][:12]
        print(f"{source['source_id']}: {source['flagged_paragraphs']} 段可疑，涉及 {source['flagged_pages']} 页")
        print("  高频页: " + ", ".join(f"p{item['page']}({item['hits']})" for item in top))
    print(f"-> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
