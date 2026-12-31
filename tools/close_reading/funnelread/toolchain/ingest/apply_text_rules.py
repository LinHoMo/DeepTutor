#!/usr/bin/env python3
"""Apply a JSON rule list of OCR text corrections, asserting expected hit counts.

规则文件形如：
    {"rules": [{"from": "人市", "to": "入市", "expected": 45, "reason": "…", "verified_by": "p145/p187"}]}

每条规则都会核对实际命中数是否等于 expected：数量对不上就整体失败，不写入，
避免规则静默失效或误伤新文本。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.reports import write_json  # noqa: E402  报告写入带历史副本
from lib.textrules import apply_rules  # noqa: E402  规则替换唯一实现


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--rules", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    text = args.input.read_text(encoding="utf-8")
    rules = json.loads(args.rules.read_text(encoding="utf-8"))["rules"]

    text, applied, failures = apply_rules(text, rules)

    report = {
        "method": "按规则批量纠正系统性 OCR 误读；命中数与预期不一致即中止",
        "target": args.input.name,
        "rules_total": len(rules),
        "rules_applied": len(applied),
        "replacements": sum(item["applied"] for item in applied),
        "applied_rules": applied,
        "failures": failures,
    }
    write_json(args.report, report)

    for item in applied:
        print(f"  {item['from']} -> {item['to']}  {item['applied']} 处")
    for failure in failures:
        print(f"  FAIL {failure}")
    print(f"replacements={report['replacements']} -> {args.report}")

    if failures:
        return 1
    if not args.dry_run and applied:
        args.input.write_text(text, encoding="utf-8", newline="\n")
        print(f"written -> {args.input}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
