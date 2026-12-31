#!/usr/bin/env python3
"""Join line breaks that OCR inserted inside a paragraph.

Scanned-book OCR emits one physical line per printed line, so a semantic
paragraph arrives with a newline every ~30 characters. Those newlines are not
paragraph boundaries: blank lines, headings and page markers are.

This stage only *joins* lines inside a block and never splits one, so block
boundaries - and therefore ``Sxxx#Cxxx-Pxxxx`` numbering - stay exactly as they
were, and every existing source reference keeps resolving.

Removing the intra-paragraph newlines also matters downstream: the chunker
treats ``\\n`` as a legal cut point, so it used to slice chunks mid-sentence at
an arbitrary OCR line break. With the newlines gone it falls back to sentence
punctuation.

Usage:
    python scripts/ingest/reflow_wrapped_text.py <input.md> <output.md>
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Tuple

TERMINAL = set("。！？!?…；;")
CLOSERS = set("”’\"'）)】》」』")


def _strip_closers(line: str) -> str:
    text = line.rstrip()
    while text and (text[-1] in CLOSERS or text[-1].isspace()):
        text = text[:-1]
    return text


def ends_sentence(line: str) -> bool:
    """True when the line closes a sentence (used for reporting only)."""
    text = _strip_closers(line)
    return bool(text) and text[-1] in TERMINAL


def reflow(text: str) -> Tuple[str, dict]:
    """Join wrapped lines inside blocks; block boundaries are untouched."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    out: List[str] = []
    buffer = ""
    stats = {"joined": 0, "blocks": 0, "bad_end_blocks": 0}

    def flush() -> None:
        nonlocal buffer
        if buffer:
            out.append(buffer)
            stats["blocks"] += 1
            if not ends_sentence(buffer):
                stats["bad_end_blocks"] += 1
            buffer = ""

    for raw in lines:
        stripped = raw.strip()

        if not stripped:
            flush()
            out.append("")
            continue

        if stripped.startswith("<!--") or stripped.startswith("#"):
            flush()
            out.append(raw.rstrip())
            continue

        if buffer:
            buffer += stripped
            stats["joined"] += 1
        else:
            buffer = stripped

    flush()

    cleaned: List[str] = []
    blank = False
    for line in out:
        if not line.strip():
            if blank:
                continue
            blank = True
            cleaned.append("")
        else:
            blank = False
            cleaned.append(line)

    return "\n".join(cleaned).rstrip() + "\n", stats


def _report(text: str) -> dict:
    """Measure semantic paragraphs (blank-line separated groups), not physical lines."""
    paragraphs = []
    buffer = ""
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("<!--") or stripped.startswith("#"):
            if buffer:
                paragraphs.append(buffer)
                buffer = ""
            continue
        buffer += stripped
    if buffer:
        paragraphs.append(buffer)
    lengths = [len(item) for item in paragraphs]
    return {
        "paragraphs": len(paragraphs),
        "mean_length": round(sum(lengths) / len(lengths), 1) if lengths else 0,
        "max_length": max(lengths) if lengths else 0,
        "lines": len([line for line in text.split("\n") if line.strip()]),
    }


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    source = args.input.read_text(encoding="utf-8")
    before = _report(source)
    result, stats = reflow(source)
    after = _report(result)
    args.output.write_text(result, encoding="utf-8", newline="\n")

    print(f"lines joined: {stats['joined']}")
    print(f"paragraphs: {before['paragraphs']} -> {after['paragraphs']} (must be equal)")
    print(f"mean paragraph length: {before['mean_length']} -> {after['mean_length']}")
    print(f"-> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
