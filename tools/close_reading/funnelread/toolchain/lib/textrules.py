"""带 expected 断言的文本规则替换：纠错链唯一实现。"""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple


def apply_rules(text: str, rules: Sequence[Dict]) -> Tuple[str, List[Dict], List[str]]:
    """按规则替换；命中数与 expected 不符则该条不写入并记入 failures。"""
    applied: List[Dict] = []
    failures: List[str] = []
    for rule in rules:
        source = rule["from"]
        target = rule["to"]
        expected = rule.get("expected")
        actual = text.count(source)
        if expected is not None and actual != expected:
            failures.append(f"{source} -> {target}: 期望 {expected} 处，实际 {actual} 处")
            continue
        text = text.replace(source, target)
        applied.append({**rule, "applied": actual})
    return text, applied, failures
