#!/usr/bin/env python3
"""Record a text-load audit for every parent and child chunk.

This proves that chunk text was loaded and hashed in this run. It does NOT prove
comprehension; the report says so explicitly.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import sha256_text  # noqa: E402
from lib.source_registry import discover_sources  # noqa: E402


def audit_file(path: Path) -> Dict[str, Any]:
    chunks: List[Dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            text = item.get("text")
            # "loaded" 必须反映真实加载结果：文本缺失/为空、或声明字数与实际不符，
            # 都说明这一块没有可核对的正文，不能写死 True 让审计恒通过。
            usable = isinstance(text, str) and bool(text.strip())
            declared = item.get("char_count")
            consistent = usable and (declared is None or declared == len(text))
            chunks.append(
                {
                    "chunk_id": item.get("chunk_id"),
                    "sequence": item.get("sequence"),
                    "chapter_id": item.get("chapter_id"),
                    "char_count": declared if declared is not None else len(text or ""),
                    "sha256": sha256_text(text) if usable else "",
                    "loaded": bool(usable and consistent),
                    "load_problem": (
                        ""
                        if usable and consistent
                        else ("text 缺失或为空" if not usable else f"char_count={declared} 与实际 {len(text)} 不符")
                    ),
                }
            )
    return {
        "file": path.name,
        "total_chunks": len(chunks),
        "loaded_chunks": sum(1 for chunk in chunks if chunk["loaded"]),
        "total_chars": sum(chunk["char_count"] for chunk in chunks),
        "chunks": chunks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output-dir-name", default="quality")
    args = parser.parse_args()

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "text_load_and_sha256",
        "caveat": "本审计只证明分块文本被加载并哈希，不证明模型已理解或正确萃取；理解质量另由证据相关性评估。",
        "sources": {},
    }
    for source_id, extracted in discover_sources(args.results_dir).items():
        source_dir = extracted.relative_to(args.results_dir).as_posix()
        report["sources"][source_id] = {
            "directory": source_dir,
            "files": {
                kind: audit_file(extracted / f"{kind}.jsonl")
                for kind in ("parents", "children")
                if (extracted / f"{kind}.jsonl").is_file()
            },
        }

    for source_id, source in report["sources"].items():
        parents = source["files"].get("parents", {})
        summary = {
            "file": "reading-coverage.json",
            "source_id": source_id,
            "covered_chunks": parents.get("loaded_chunks", 0),
            "total_chunks": parents.get("total_chunks", 0),
            "complete": parents.get("loaded_chunks", 0) == parents.get("total_chunks", 0),
        }
        out = args.results_dir / source["directory"] / args.output_dir_name / "reading-coverage.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    output = args.results_dir / args.output_dir_name / "reading-coverage-audit.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for source_id, source in report["sources"].items():
        parents = source["files"].get("parents", {})
        print(f"{source_id}: {parents.get('loaded_chunks')}/{parents.get('total_chunks')} parents loaded")
    print(f"-> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
