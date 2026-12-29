#!/usr/bin/env python3
"""Clean OCR Markdown from scanned books before structured preparation."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path
from typing import List, Optional, Sequence, Set, Tuple

PAGE_RE = re.compile(r"^\s*<!--\s*(?:page|p\.|页码|页)\s*[:=#]?\s*(\d+)\s*-->\s*$", re.IGNORECASE)
PART_RE = re.compile(
    r"^\s*第[一二三四五六七八九十百零〇0-9]+部分\s*[“\"']?[^”\"'\n]{0,40}[”\"']?\s*$"
)
PAGE_NUMBER_RE = re.compile(r"^\s*[0-9]{1,4}[.\-]?\s*$")
CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")
NOISE_KEYWORDS = (
    "投资战略",
    "LIDAXIAO",
    "Daxiao",
    "CONTENTS",
    "第三版",
    "第=版",
    "李大霄",
    "李大雷",
    "李大震",
    "李大直",
)
TRAILING_PUNCTUATION_RE = re.compile(r"[。！？!?；;:：,，、]$")
TOC_PAGE_RE = re.compile(r"/\s*\d+")
IMAGE_RE = re.compile(r"<!--\s*Image omitted\s*-->", re.IGNORECASE)


def normalize_heading(value: str) -> str:
    value = re.sub(r"\s+", "", value)
    return re.sub(r"[“”\"'‘’《》〈〉()（）\[\]【】:：,，。.!！?？;；、\-—_/\\]", "", value)


def has_chinese(value: str) -> bool:
    return bool(CHINESE_RE.search(value))


def chinese_ratio(value: str) -> float:
    if not value:
        return 0.0
    return len(CHINESE_RE.findall(value)) / len(value)


def is_noise_line(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return True
    if PAGE_RE.match(stripped) or IMAGE_RE.match(stripped):
        return False
    if PAGE_NUMBER_RE.fullmatch(stripped):
        return True
    if TOC_PAGE_RE.search(stripped):
        return True
    if any(keyword.lower() in stripped.lower() for keyword in NOISE_KEYWORDS):
        return True
    if len(stripped) <= 12 and not has_chinese(stripped):
        return True
    return False


def split_pages(text: str) -> List[Tuple[int, List[str]]]:
    pages: List[Tuple[int, List[str]]] = []
    current_page: Optional[int] = None
    current_lines: List[str] = []
    for line in text.splitlines():
        match = PAGE_RE.match(line)
        if match:
            if current_page is not None:
                pages.append((current_page, current_lines))
            current_page = int(match.group(1))
            current_lines = []
        else:
            current_lines.append(line)
    if current_page is not None:
        pages.append((current_page, current_lines))
    return pages


def load_known_headings(path: Optional[Path]) -> Set[str]:
    if path is None:
        return set()
    values = path.read_text(encoding="utf-8").splitlines()
    return {normalize_heading(value) for value in values if value.strip()}


def detect_running_headers(pages: Sequence[Tuple[int, List[str]]], threshold: int) -> Set[str]:
    counts: Counter = Counter()
    for _, lines in pages:
        seen_on_page: Set[str] = set()
        for line in lines:
            value = line.strip()
            if len(value) < 4 or len(value) > 40 or is_noise_line(value):
                continue
            seen_on_page.add(value)
        for value in seen_on_page:
            counts[value] += 1
    return {value for value, count in counts.items() if count >= threshold}


def next_nonempty(lines: Sequence[str], start: int) -> str:
    for line in lines[start:]:
        value = line.strip()
        if value and not IMAGE_RE.match(value) and not PAGE_RE.match(value):
            return value
    return ""


def clean_ocr_markdown(
    text: str,
    known_headings: Set[str],
    body_start_page: Optional[int],
    header_threshold: int,
) -> str:
    pages = split_pages(text)
    running_headers = detect_running_headers(pages, header_threshold)
    emitted_parts: Set[str] = set()
    output: List[str] = []

    for page_number, lines in pages:
        if body_start_page is not None and page_number < body_start_page:
            continue
        output.append(f"<!-- Page {page_number} -->")

        index = 0
        while index < len(lines):
            value = lines[index].strip()
            if not value:
                index += 1
                continue

            if IMAGE_RE.match(value):
                output.append("")
                index += 1
                continue

            if len(value) <= 50 and PART_RE.fullmatch(value):
                part_key = normalize_heading(value)[:14]
                if part_key and part_key not in emitted_parts:
                    emitted_parts.add(part_key)
                    output.extend(["", f"# {value}", ""])
                index += 1
                continue

            if is_noise_line(value) or value in running_headers:
                index += 1
                continue

            normalized = normalize_heading(value)
            if normalized and normalized in known_headings:
                output.extend(["", f"## {value}", ""])
                index += 1
                continue

            following = next_nonempty(lines, index + 1)
            if (
                4 <= len(value) <= 22
                and chinese_ratio(value) >= 0.5
                and not TRAILING_PUNCTUATION_RE.search(value)
                and len(following) >= 20
                and not following.startswith("#")
                and PAGE_NUMBER_RE.fullmatch(following) is None
            ):
                output.extend(["", f"### {value}", ""])
                index += 1
                continue

            output.append(value)
            index += 1

    cleaned = "\n".join(output)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip() + "\n"


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="OCR 提取出的 Markdown 文件")
    parser.add_argument("output", type=Path, help="清洗后的 Markdown 输出路径")
    parser.add_argument("--known-headings", type=Path, help="可选：每行一个目录标题，用于提升章节识别准确率")
    parser.add_argument("--body-start-page", type=int, help="可选：正文起始 PDF 页码，之前的页会被丢弃")
    parser.add_argument("--header-threshold", type=int, default=5, help="同一行在多少页出现后视为重复页眉")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    text = args.input.read_text(encoding="utf-8")
    cleaned = clean_ocr_markdown(
        text,
        load_known_headings(args.known_headings),
        args.body_start_page,
        args.header_threshold,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(cleaned, encoding="utf-8", newline="\n")
    print(f"已清洗 {args.input} -> {args.output}，保留 {len(cleaned)} 个字符。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
