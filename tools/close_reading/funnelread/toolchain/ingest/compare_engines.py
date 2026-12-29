#!/usr/bin/env python3
"""Compare extraction engines page-by-page against a human-verified ground truth.

指标：
- CER（字符错误率）= 编辑操作数 / ground truth 字符数。用 ``difflib`` 的 opcodes 近似：
  替换取较长片段、插入/删除取片段长度；空白与 Markdown 标记先归一化再算。
- 数字召回：ground truth 里的数字（点位/年份/比率）是否在候选文本中出现。
- 长度比：候选/真值字符数，用来暴露"整段丢失"。

用法：
    python scripts/ingest/compare_engines.py --golden-dir tests/golden/pages \
        --candidate "docling=tests/golden/pages/docling-p{page}.md" \
        --candidate "vision_raw=project/investing/extracted/pdf-li-daxiao/content.raw.md" \
        --output project/investing/quality/engine-benchmark.json
"""

from __future__ import annotations

import argparse
import difflib
import html
import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Tuple

PAGE_MARK = re.compile(r"<!--\s*(?:Page|pages:)\s*[:=#]?\s*(\d+)")
NUM = re.compile(r"\d+(?:\.\d+)?")


def split_pages(text: str) -> Dict[int, str]:
    pages: Dict[int, str] = {}
    current = None
    buffer: List[str] = []
    for line in text.splitlines():
        match = PAGE_MARK.search(line)
        if match:
            if current is not None:
                pages[current] = "\n".join(buffer)
            current = int(match.group(1))
            buffer = []
            continue
        if current is not None and not line.strip().startswith("<!--"):
            buffer.append(line)
    if current is not None:
        pages[current] = "\n".join(buffer)
    return pages


def normalize(text: str) -> str:
    text = html.unescape(text)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"\s+", "", text)
    return text


def normalize_spaced(text: str) -> str:
    """保留单空格：数字抽取不能先删空白，否则相邻行的数字会粘成 '1222440'。"""
    text = html.unescape(text)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)
    return re.sub(r"[ \t]+", " ", text)


def cer(golden: str, candidate: str) -> float:
    if not golden:
        return 1.0
    matcher = difflib.SequenceMatcher(None, golden, candidate, autojunk=False)
    cost = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            cost += max(i2 - i1, j2 - j1)
        elif tag in ("delete", "insert"):
            cost += (i2 - i1) + (j2 - j1)
    return cost / len(golden)


def number_recall(golden: str, candidate: str) -> Tuple[float, List[str]]:
    wanted = NUM.findall(golden)
    if not wanted:
        return 1.0, []
    missing = [token for token in wanted if token not in candidate]
    recall = 1 - len(missing) / len(wanted)
    return recall, missing


def load_candidate(spec: str, pages: List[int]) -> Dict[int, str]:
    name, _, path = spec.partition("=")
    path_obj = Path(path)
    result: Dict[int, str] = {}
    for page in pages:
        if "{page}" in path:
            page_path = Path(path.replace("{page}", str(page)))
            if page_path.is_file():
                result[page] = page_path.read_text(encoding="utf-8")
            continue
        if page not in result:
            if not path_obj.is_file():
                break
            result = split_pages(path_obj.read_text(encoding="utf-8"))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden-dir", type=Path, required=True)
    parser.add_argument("--candidate", action="append", default=[], help="name=path，path 可含 {page}")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--decision", default="", help="写入报告的决策说明")
    args = parser.parse_args()

    goldens = {}
    for path in sorted(args.golden_dir.glob("*-p*.txt")):
        match = re.search(r"-p(\d+)\.txt$", path.name)
        if match:
            goldens[int(match.group(1))] = path.read_text(encoding="utf-8")
    pages = sorted(goldens)

    report = {"pages": pages, "engines": [], "caveat": "", "decision": args.decision}
    for spec in args.candidate:
        name = spec.partition("=")[0]
        candidate_pages = load_candidate(spec, pages)
        rows = []
        for page in pages:
            golden = normalize(goldens[page])
            candidate = normalize(candidate_pages.get(page, ""))
            golden_spaced = normalize_spaced(goldens[page])
            candidate_spaced = normalize_spaced(candidate_pages.get(page, ""))
            if not candidate:
                rows.append({"page": page, "cer": 1.0, "number_recall": 0.0, "length_ratio": 0.0, "missing_numbers": []})
                continue
            recall, missing = number_recall(golden_spaced, candidate_spaced)
            rows.append(
                {
                    "page": page,
                    "cer": round(cer(golden, candidate), 4),
                    "number_recall": round(recall, 4),
                    "length_ratio": round(len(candidate) / len(golden), 3),
                    "missing_numbers": missing,
                }
            )
        total_gt = sum(len(normalize(goldens[page])) for page in pages)
        weighted = 0.0
        for row in rows:
            weighted += row["cer"] * len(normalize(goldens[row["page"]]))
        report["engines"].append(
            {
                "engine": name,
                "pages": rows,
                "mean_cer": round(weighted / total_gt, 4) if total_gt else None,
                "mean_number_recall": round(sum(row["number_recall"] for row in rows) / len(rows), 4),
            }
        )

    report["caveat"] = (
        f"真值由助手对 200dpi 原页逐段转录（{', '.join('p' + str(page) for page in pages)}），"
        "页眉页脚与插图未计入；vision_raw 取 content.raw.md（矫正前），"
        "vision_corrected 取 content.frontmatter.md（前置层视觉矫正后），因此后者只是该层的下限。"
        "页数有限，不能外推为全书质量；目录页是两类引擎共同弱项。"
    )
    print(f"pages={pages}")
    for engine in report["engines"]:
        print(f"{engine['engine']}: mean_cer={engine['mean_cer']:.2%} number_recall={engine['mean_number_recall']:.2%}")
        for row in engine["pages"]:
            print(f"  p{row['page']}: cer={row['cer']:.2%} len_ratio={row['length_ratio']} numbers={row['number_recall']:.0%} missing={row['missing_numbers']}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"-> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
