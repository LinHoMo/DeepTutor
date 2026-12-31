"""分块策略 A/B 对比：同一本书换几个块大小，看切出来的块到底差在哪。

为什么需要：项目只有一套切法时，没人能回答"换一种切法，引用还成立吗、硬切会不会变多"。
本脚本不重建书、不改任何产物，只在内存里按多个 target 重新切一遍，输出可比指标：

- 块数、字符分位数、超 target 的块（长段硬切的结果）
- 可疑硬切（末字不是句读，且不属于署名/版权页/图表题注/短标题）
- 短块、跨章块
- 段落引用覆盖率（切完后有多少段落被块覆盖，必须 100%）

用法：
    python scripts/core/compare_chunk_profiles.py --results-dir project/investing \
        --profiles 400,700,1200,2000 --output project/investing/quality/chunk-profiles.json
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Dict, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.inspect_chunks import classify_end  # noqa: E402
from lib.reports import write_json  # noqa: E402
from lib.source_registry import discover_sources  # noqa: E402
from core.prepare_book import assign_identifiers, chunk_chapters, parse_markdown  # noqa: E402

COMMENT_RE = re.compile(r"^\s*<!--.*-->\s*$")


def load_chapters(content_md: Path):
    """content.md 去掉注释行后等价于分块输入；用它还原章节与段落。"""
    text = content_md.read_text(encoding="utf-8")
    text = "\n".join(line for line in text.splitlines() if not COMMENT_RE.match(line))
    chapters = parse_markdown(text)
    assign_identifiers(chapters)
    return chapters


def chapter_of(ref: str) -> str:
    body = ref.split("#", 1)[-1]
    return body.split("-", 1)[0]


def profile_metrics(chapters, target: int, kind: str = "CH") -> Dict:
    chunks = chunk_chapters(chapters, "SXXX", target, kind)
    lengths = [chunk["char_count"] for chunk in chunks]
    over_target = [chunk["chunk_id"] for chunk in chunks if chunk["char_count"] > target]
    hard_cuts = [chunk for chunk in chunks if chunk["text"].rstrip()[-1:] not in set("。！？!?；;：:，,、.）)]》」』”’\"'")]
    hard_cut_classes: Dict[str, int] = {}
    for chunk in hard_cuts:
        label = classify_end(chunk["text"])
        hard_cut_classes[label] = hard_cut_classes.get(label, 0) + 1
    cross = [
        chunk["chunk_id"]
        for chunk in chunks
        if len({chapter_of(ref) for ref in chunk["source_refs"]}) > 1
    ]
    covered = {ref for chunk in chunks for ref in chunk["source_refs"]}
    total_paragraphs = sum(len([p for p in chapter.paragraphs if p.text]) for chapter in chapters)
    total_chars = sum(len(p.text) for chapter in chapters for p in chapter.paragraphs if p.text)
    chunk_chars = sum(lengths)

    return {
        "target": target,
        "kind": kind,
        "chunk_count": len(chunks),
        "chars": {
            "sum": chunk_chars,
            "mean": round(statistics.mean(lengths), 1) if lengths else 0,
            "p50": round(statistics.median(lengths), 1) if lengths else 0,
            "max": max(lengths) if lengths else 0,
        },
        "over_target_count": len(over_target),
        "hard_cut_count": len(hard_cuts),
        "hard_cut_classes": hard_cut_classes,
        "hard_cut_suspicious": hard_cut_classes.get("suspicious", 0),
        "short_chunk_count": sum(1 for length in lengths if length < 150),
        "cross_chapter_count": len(cross),
        "paragraphs_total": total_paragraphs,
        "paragraphs_covered": len(covered),
        "paragraph_coverage": round(len(covered) / total_paragraphs, 4) if total_paragraphs else 1.0,
        "char_coverage": round(chunk_chars / total_chars, 4) if total_chars else 1.0,
    }


def source_report(directory: Path, profiles: Sequence[int]) -> Dict:
    content = directory / "content.md"
    report = {"directory": directory.name, "ok": False, "problems": [], "profiles": []}
    if not content.exists():
        report["problems"].append("缺少 content.md")
        return report
    chapters = load_chapters(content)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    stats = manifest.get("statistics", {})
    report["source_id"] = manifest.get("source_id")
    report["chapters"] = len(chapters)
    report["paragraphs"] = sum(len([p for p in chapter.paragraphs if p.text]) for chapter in chapters)
    if stats.get("chapter_count") and stats["chapter_count"] != report["chapters"]:
        report["problems"].append(
            f"解析章数 {report['chapters']} 与 manifest {stats['chapter_count']} 不一致"
        )
    report["profiles"] = [profile_metrics(chapters, target) for target in profiles]
    report["ok"] = not report["problems"]
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="分块策略 A/B 对比")
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--profiles", default="400,700,1200,2000", help="逗号分隔的块大小")
    parser.add_argument("--output", type=Path, help="报告输出路径")
    args = parser.parse_args(argv)

    profiles = [int(item) for item in args.profiles.split(",") if item.strip()]
    sources = [source_report(path, profiles) for path in discover_sources(args.results_dir).values()]
    report = {
        "method": "同一 content.md 在内存里按多个 target 重切；不改任何产物",
        "profiles": profiles,
        "definition": {
            "over_target": "块字符超过 target，通常来自超长段落被 _split_long_paragraph 强切",
            "hard_cut_suspicious": "末字不是句读，且不属于署名/版权页/图表题注/短标题",
            "paragraph_coverage": "切完后被块覆盖的段落占比，必须 1.0",
            "cross_chapter": "一个块包含多个章节的段落，父块应避免",
        },
        "sources": sources,
    }
    if args.output:
        write_json(args.output, report)

    for source in sources:
        print(f"== {source.get('source_id')} {source['directory']} chapters={source.get('chapters')} paragraphs={source.get('paragraphs')}")
        for profile in source["profiles"]:
            print(
                f"  target={profile['target']:>5} chunks={profile['chunk_count']:>4} "
                f"p50={profile['chars']['p50']:>6} max={profile['chars']['max']:>5} "
                f"over={profile['over_target_count']:>3} suspicious={profile['hard_cut_suspicious']:>3} "
                f"short={profile['short_chunk_count']:>3} cross={profile['cross_chapter_count']:>3} "
                f"coverage={profile['paragraph_coverage']}"
            )
        for problem in source["problems"]:
            print(f"  FAIL {problem}")
    if args.output:
        print(f"-> {args.output}")
    return 0 if all(source["ok"] for source in sources) else 1


if __name__ == "__main__":
    raise SystemExit(main())
