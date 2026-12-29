#!/usr/bin/env python3
"""Apply visually confirmed OCR corrections to a separate, auditable text layer.

The raw OCR and cleaned text are never modified. Each correction must come from a
visual observation record, and every replacement is counted in a JSON report.
Whitespace-tolerant matching is used because OCR line wraps often split words.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import portable_path  # noqa: E402


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def collect_corrections(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    corrections: List[Dict[str, Any]] = []
    for observation in record.get("observations", []):
        for correction in observation.get("ocr_corrections", []):
            old = str(correction.get("ocr", "")).strip()
            new = str(correction.get("visual", "")).strip()
            if not old or not new:
                continue
            corrections.append({
                "page": observation.get("page"),
                "ocr": old,
                "visual": new,
                "applies_to_text": correction.get("applies_to_text", True),
            })
    return corrections


def apply_corrections(text: str, corrections: List[Dict[str, Any]]) -> tuple[str, List[int]]:
    counts: List[int] = []
    for item in corrections:
        old = item["ocr"]
        # Structural notes are not literal strings; skip them explicitly.
        if not item["applies_to_text"]:
            counts.append(0)
            continue
        pattern = r"\s*".join(re.escape(char) for char in old)
        text, count = re.subn(pattern, item["visual"], text)
        counts.append(count)
    return text, counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, required=True, help="visual-review-record.json")
    parser.add_argument("--sources", nargs="+", type=Path, required=True, help="text files to correct")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="写回源文件（清洗层）。默认另存为 *.visual-corrected.md，但该派生层不参与分块与引用，容易造成“改过但其实没进证据基座”。",
    )
    args = parser.parse_args()

    record = load_json(args.record)
    corrections = collect_corrections(record)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    report_corrections: List[Dict[str, Any]] = []
    total_applied = 0
    for item in corrections:
        per_source: Dict[str, int] = {}
        for source in args.sources:
            text = source.read_text(encoding="utf-8")
            pattern = r"\s*".join(re.escape(char) for char in item["ocr"])
            per_source[source.name] = 0 if not item["applies_to_text"] else len(re.findall(pattern, text))
        applied = sum(per_source.values())
        total_applied += applied
        report_corrections.append({**item, "matches_per_source": per_source, "total_matches": applied, "applied": applied > 0})

    for source in args.sources:
        text = source.read_text(encoding="utf-8")
        corrected, _ = apply_corrections(text, corrections)
        target = source if args.in_place else args.output_dir / f"{source.stem}.visual-corrected.md"
        target.write_text(corrected, encoding="utf-8", newline="\n")
        print(f"{source.name} -> {'in-place' if args.in_place else target.name}")

    report = {
        "method": "visually confirmed OCR corrections applied to a derived text layer; originals are untouched",
        "record": portable_path(args.record, args.output_dir),
        "sources": [portable_path(path, args.output_dir) for path in args.sources],
        "corrections": report_corrections,
        "summary": {
            "corrections_defined": len(corrections),
            "corrections_applied": sum(1 for item in report_corrections if item["applied"]),
            "replacements_total": total_applied,
            "unapplied": [item["ocr"] for item in report_corrections if not item["applied"]],
        },
        "caveat": "Corrected files are for reading and evidence location; raw OCR and original cleaned text remain the audit baseline.",
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"replacements={total_applied} -> {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
