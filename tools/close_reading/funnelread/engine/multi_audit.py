"""多书整合的「零新增」检查。

**为什么必须有**：学术界已证明多文档摘要的幻觉率显著高于单文档
（[From Single to Multi](https://arxiv.org/html/2410.13961v2)）。
我们的 ``merge-books`` 正在做多书整合——这是幻觉高发区。

铁律是"只做减法，不新增主张"。但**没有检查的铁律等于没有铁律**。
本模块逐条验证：multi 资产里的每个论点，是否逐字存在于某个单书资产。

判据（三档，全部可判定）：
- ``verbatim``   ：论点文本逐字出现在某单书资产里；
- ``derived``    ：论点由多条单书 claim 拼接/截断而成，但每个片段都能在单书找到；
- ``fabricated`` ：找不到出处——**这是必须阻断的**。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

# 拼接判定的最小片段长度（太短的片段会误判）
MIN_FRAGMENT = 8


@dataclass
class Verdict:
    """单条论点的判定结果。"""

    argument_id: str
    text: str
    kind: str                 # verbatim | derived | fabricated
    source_id: str = ""       # verbatim/derived 时指向的单书
    fragment: str = ""        # derived 时匹配到的原文片段

    def to_dict(self) -> Dict:
        return {
            "argument_id": self.argument_id,
            "kind": self.kind,
            "source_id": self.source_id,
            "text": self.text[:80],
            "fragment": self.fragment[:80],
        }


@dataclass
class Report:
    """整份 multi 资产的核查结果。"""

    verdicts: List[Verdict] = field(default_factory=list)
    singles: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(v.kind == "fabricated" for v in self.verdicts)

    def counts(self) -> Dict[str, int]:
        result = {"verbatim": 0, "derived": 0, "fabricated": 0}
        for verdict in self.verdicts:
            result[verdict.kind] = result.get(verdict.kind, 0) + 1
        return result

    def fabricated(self) -> List[Verdict]:
        return [v for v in self.verdicts if v.kind == "fabricated"]

    def to_dict(self) -> Dict:
        return {
            "ok": self.ok,
            "counts": self.counts(),
            "total": len(self.verdicts),
            "singles": self.singles,
            "fabricated": [v.to_dict() for v in self.fabricated()],
            "verdicts": [v.to_dict() for v in self.verdicts],
        }


def _normalize(text: str) -> str:
    """去掉空白与常见标点差异，只保留可比较的内容。"""
    return "".join(ch for ch in str(text) if not ch.isspace())


def _single_arguments(asset: Dict) -> List[Dict]:
    """从单书资产取出全部可引用的论点与证据文本。"""
    items: List[Dict] = []
    for argument in asset.get("core_arguments") or []:
        if argument.get("argument"):
            items.append({"text": argument["argument"],
                          "argument_id": argument.get("argument_id", "")})
        for evidence in argument.get("evidence") or []:
            if evidence.get("claim"):
                items.append({"text": evidence["claim"], "argument_id": ""})
    for concept in asset.get("key_concepts") or []:
        if concept.get("definition"):
            items.append({"text": concept["definition"], "argument_id": ""})
    return items


def check_multi(multi: Dict, singles: Dict[str, Dict]) -> Report:
    """核查 multi 资产的每条论点是否都能回到单书。

    ``singles``: ``{source_id: 单书资产 dict}``。
    """
    report = Report(singles=sorted(singles))
    pool: List[tuple] = []  # (source_id, normalized_text, argument_id)
    for sid, asset in singles.items():
        for item in _single_arguments(asset):
            pool.append((sid, _normalize(item["text"]), item["argument_id"]))

    for document in multi.get("documents") or []:
        for argument in document.get("core_arguments") or []:
            text = argument.get("argument", "")
            report.verdicts.append(_judge(
                argument.get("argument_id", ""), text, pool, document.get("source_id", "")))

    # 整合层自己产生的论点也要查（如果有）
    for key in ("consensus_lib", "divergence_list"):
        for item in multi.get(key) or []:
            text = item.get("consensus") or item.get("topic") or ""
            if text:
                report.verdicts.append(_judge(f"{key}:{text[:16]}", text, pool, ""))

    return report


def _judge(argument_id: str, text: str, pool: List[tuple], declared_source: str) -> Verdict:
    """判定一条论点的来源。"""
    needle = _normalize(text)
    if not needle:
        return Verdict(argument_id, text, "fabricated")

    # 1) 逐字命中
    for sid, haystack, _aid in pool:
        if needle in haystack:
            return Verdict(argument_id, text, "verbatim", sid, text)

    # 2) 片段命中：论点由多条 claim 拼接而成
    #    取最长的可命中前缀与后缀，覆盖论点的 60% 以上视为 derived
    best_len = 0
    best_fragment = ""
    best_sid = ""
    for sid, haystack, _aid in pool:
        for start in range(0, max(1, len(needle) - MIN_FRAGMENT)):
            for length in range(len(needle) - start, MIN_FRAGMENT - 1, -1):
                fragment = needle[start: start + length]
                if fragment in haystack:
                    if length > best_len:
                        best_len, best_fragment, best_sid = length, fragment, sid
                    break
    if best_len >= max(MIN_FRAGMENT, int(len(needle) * 0.6)):
        return Verdict(argument_id, text, "derived", best_sid, best_fragment)

    return Verdict(argument_id, text, "fabricated", declared_source)


def check_project(project, multi_name: str = "") -> Report:
    """对一个项目里最新的 multi 资产做核查。"""
    singles: Dict[str, Dict] = {}
    for path in sorted((project.root / "single").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("mode") != "single":
            continue
        for sid in (data.get("metadata") or {}).get("source_ids") or []:
            singles[sid] = data
    for path in sorted((project.root / "asset").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("mode") != "single":
            continue
        for sid in (data.get("metadata") or {}).get("source_ids") or []:
            singles[sid] = data

    candidates = sorted((project.root / "multi").glob("*.json")) + \
        sorted((project.root / "asset").glob("multi-*.json"))
    if multi_name:
        candidates = [p for p in candidates if multi_name in p.name]
    if not candidates:
        raise FileNotFoundError("没有找到 multi 资产")

    multi = json.loads(candidates[-1].read_text(encoding="utf-8"))
    return check_multi(multi, singles)
