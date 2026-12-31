"""从 content.raw.md 确定性重建前置层 content.frontmatter.md。

为什么单独有这个脚本：
- 前置层（封面/版权/目录/序）历来被排除在正文分块之外，但过去是手工切出来的，
  重建不可复现，视觉修正在这一层没有落点；
- 本脚本把"取哪些页"和"改哪些字"都写成参数与规则文件，重建结果可 diff 可复核。

用法：
    python scripts/ingest/split_frontmatter.py --raw content.raw.md --pages 1-22 \
        --output content.frontmatter.md --rules frontmatter-rules.json \
        --report quality/frontmatter-rebuild.json

规则文件沿用 apply_text_rules.py 的格式：{"rules": [{"from": ..., "to": ..., "expected": n}]}
命中数与 expected 不符即失败退出，不写入。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.reports import write_json  # noqa: E402
from lib.textrules import apply_rules  # noqa: E402

PAGE_RE = re.compile(r"<!--\s*Page\s+(\d+)\s*-->")


def parse_pages(spec: str) -> List[int]:
    pages: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            pages.extend(range(int(start), int(end) + 1))
        else:
            pages.append(int(part))
    return pages


def split_pages(text: str) -> Dict[int, str]:
    """返回 {页号: 该页正文}，忽略第一个标记之前的残留内容。"""
    blocks: Dict[int, str] = {}
    matches = list(PAGE_RE.finditer(text))
    for index, match in enumerate(matches):
        page = int(match.group(1))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        blocks[page] = text[match.end() : end]
    return blocks


def render(blocks: Dict[int, str], pages: Sequence[int]) -> str:
    parts = []
    for page in pages:
        body = blocks.get(page, "").strip("\n")
        parts.append(f"<!-- Page {page} -->\n\n{body}".rstrip())
    return "\n\n\n".join(parts) + "\n"


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def compare_pages(blocks: Dict[int, str], current: Dict[int, str], pages: Sequence[int]) -> List[int]:
    """逐页比较 raw 与现有前置层；返回正文不一致的页号。"""
    drifted: List[int] = []
    for page in pages:
        left = blocks.get(page, blocks.get(str(page), ""))
        right = current.get(page, current.get(str(page), ""))
        if normalize(left) != normalize(right):
            drifted.append(page)
    return drifted


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="重建前置层 Markdown")
    parser.add_argument("--raw", type=Path, required=True, help="content.raw.md（审计基线）")
    parser.add_argument("--pages", required=True, help="前置层页号范围，例如 1-22")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rules", type=Path, help="可选的视觉纠错规则文件（带 expected）")
    parser.add_argument("--report", type=Path, help="重建报告输出路径")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="只比对 raw 与现有前置层，报告漂移页；漂移页不在 --allow-pages 内则退出码 2",
    )
    parser.add_argument("--allow-pages", default="", help="允许与 raw 不一致的页（规则/手工修正的结果）")
    args = parser.parse_args(argv)

    raw = args.raw.read_text(encoding="utf-8")
    blocks = split_pages(raw)
    pages = parse_pages(args.pages)
    missing = [page for page in pages if page not in blocks]
    if missing:
        print(f"raw 缺少前置层页：{missing}")
        return 1

    if args.check:
        current = ""
        if args.output.exists():
            current = args.output.read_text(encoding="utf-8")
        expected = render(blocks, pages)
        if args.rules and args.rules.exists():
            rules = json.loads(args.rules.read_text(encoding="utf-8"))["rules"]
            expected, _, failures = apply_rules(expected, rules)
            if failures:
                for failure in failures:
                    print(f"  FAIL {failure}")
                return 2
        if normalize(expected) == normalize(current):
            print(f"frontmatter check: pages={len(pages)} reproducible")
            return 0
        current_blocks = split_pages(current)
        drifted = compare_pages(split_pages(expected), current_blocks, pages)
        allowed = set(parse_pages(args.allow_pages)) if args.allow_pages else set()
        unexpected = [page for page in drifted if page not in allowed]
        print(f"frontmatter check: drifted={drifted} unexpected={unexpected}")
        return 2

    text = render(blocks, pages)
    applied: List[dict] = []
    failures: List[str] = []
    if args.rules and args.rules.exists():
        rules = json.loads(args.rules.read_text(encoding="utf-8"))["rules"]
        text, applied, failures = apply_rules(text, rules)

    if not args.dry_run:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8", newline="\n")

    report = {
        "method": "从 content.raw.md 按页标记切出前置层；规则替换带 expected 断言",
        "raw": args.raw.name,
        "pages": pages,
        "page_count": len(pages),
        "rules_applied": len(applied),
        "replacements": sum(item["applied"] for item in applied),
        "failures": failures,
        "output": args.output.name,
        "written": not args.dry_run,
    }
    if args.report:
        write_json(args.report, report)

    print(f"frontmatter pages={len(pages)} replacements={report['replacements']} -> {args.output}")
    for failure in failures:
        print(f"  FAIL {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
