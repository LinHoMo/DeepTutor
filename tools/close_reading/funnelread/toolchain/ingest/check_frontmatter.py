"""校验前置层是否可由 raw + 规则文件确定性重建。

遍历 <results-dir>/extracted/*，凡存在 content.frontmatter.md 的来源：
- 必须有 content.raw.md（审计基线）与 frontmatter-rules.json（规则单源）；
- 按规则重建后与现有前置层逐页比对，任何不一致都算失败。

用法：
    python scripts/ingest/check_frontmatter.py --results-dir project/investing
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.reports import write_json  # noqa: E402
from ingest.split_frontmatter import compare_pages, normalize, render, split_pages  # noqa: E402
from lib.textrules import apply_rules  # noqa: E402
import json


def check_source(directory: Path) -> dict:
    front = directory / "content.frontmatter.md"
    raw = directory / "content.raw.md"
    rules_path = directory / "frontmatter-rules.json"
    result = {"directory": directory.name, "ok": False, "problems": []}

    if not front.exists():
        result.update(skipped=True, reason="没有前置层，无需校验")
        return result
    for path in (raw, rules_path):
        if not path.exists():
            result["problems"].append(f"缺少 {path.name}，前置层不可重建")
    if result["problems"]:
        return result

    current = front.read_text(encoding="utf-8")
    pages = sorted(split_pages(current).keys())
    expected = render(split_pages(raw.read_text(encoding="utf-8")), pages)
    rules = json.loads(rules_path.read_text(encoding="utf-8"))["rules"]
    expected, applied, failures = apply_rules(expected, rules)
    if failures:
        result["problems"].extend(failures)
        return result
    if normalize(expected) != normalize(current):
        drifted = compare_pages(split_pages(expected), split_pages(current), pages)
        result["problems"].append(f"重建结果与现有前置层不一致，页：{drifted}")
        return result

    result.update(ok=True, pages=len(pages), rules=len(applied))
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="前置层可重建性校验")
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="报告输出路径")
    args = parser.parse_args(argv)

    extracted = args.results_dir / "extracted"
    sources = [check_source(path) for path in sorted(extracted.glob("*")) if path.is_dir()]
    checked = [item for item in sources if not item.get("skipped")]
    failed = [item for item in checked if not item["ok"]]

    report = {"method": "raw + frontmatter-rules.json 重建后逐页比对", "sources": sources}
    if args.output:
        write_json(args.output, report)

    for item in checked:
        state = "ok" if item["ok"] else "FAIL " + "; ".join(item["problems"])
        print(f"{item['directory']}: {state}")
    print(f"frontmatter reproducible={len(checked) - len(failed)}/{len(checked)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
