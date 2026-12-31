#!/usr/bin/env python3
"""Validate capability packs: fields, anchors, verbatim overlap, router size.

为什么需要这个脚本：能力卡最容易退化成两种东西——"正确的废话"，或者
把原文整段搬过来改个标题。前者靠"必须写 do_not_trigger / failure_modes"
拦住（build_pack 已强制），后者靠本脚本的原文重叠检测：

- 把卡片文本切成 20 字的滑动窗口，逐窗在本书语料里查找；
- 命中率超过阈值即失败——说明卡片在复制原文，而不是提炼；
- 锚点必须能在 `content*.md` 里解析，和 `verify_refs.py` 用同一套判定。

用法：
    python scripts/export/check_pack.py --packs-dir packs/investing --results-dir project/investing
    python scripts/export/check_pack.py --packs-dir packs/investing --no-refs   # 无数据时只查结构
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import asset_files  # noqa: E402
from core import verify_refs

WINDOW = 20
STRIDE = 10
MAX_OVERLAP_RATIO = 0.05
MAX_SKILL_LINES = 500

def load_caps(book_dir: Path) -> Dict:
    return json.loads((book_dir / "capabilities.json").read_text(encoding="utf-8"))

def sha256_file(path: Path) -> str:
    """唯一实现：lib.asset_metrics -> funnelread.core.store（大写、流式）。"""
    import sys
    for _parent in Path(__file__).resolve().parents:
        if (_parent / "lib" / "asset_metrics.py").is_file():
            if str(_parent) not in sys.path:
                sys.path.insert(0, str(_parent))
            break
    from lib.asset_metrics import sha256_file
    return sha256_file(path)

def check_binding(
    sid: str,
    caps: Dict,
    cards: List[Dict],
    results_dir: Path,
    problems: List[str],
) -> tuple[bool, Dict | None, List[str]]:
    """对账：能力包是否绑定当前资产，且每条论点有卡片或明确不立卡的理由。"""
    rel = caps.get("asset")
    if not rel:
        problems.append(f"{sid}: capabilities.json 未写 asset，无法与资产对账")
        return False, None, []
    asset_path = results_dir / rel
    if not asset_path.is_file():
        problems.append(f"{sid}: 绑定资产 {rel} 不存在")
        return False, None, []
    actual = sha256_file(asset_path)
    expected = str(caps.get("asset_sha256") or "").upper()  # 大小写无关：兼容历史小写记录
    bound = expected == actual
    if not expected:
        problems.append(f"{sid}: 未写 asset_sha256，无法判断能力包是否随资产更新")
    elif not bound:
        problems.append(
            f"{sid}: 能力包绑定哈希过期（expected {expected[:12]}… actual {actual[:12]}…），需重写卡片并更新哈希"
        )

    asset = json.loads(asset_path.read_text(encoding="utf-8"))
    argument_ids = {row["argument_id"] for row in asset.get("core_arguments", [])}
    carded = set()
    orphan_cards = []
    for card in cards:
        ids = card.get("argument_ids") or []
        if not ids:
            orphan_cards.append(card["id"])
            if not card.get("coverage_note"):
                problems.append(f"{card['id']}: 未绑定论点，且没有 coverage_note 说明为什么仍保留")
            continue
        for aid in ids:
            if aid not in argument_ids:
                problems.append(f"{card['id']}: argument_ids 指向不存在的论点 {aid}")
            carded.add(aid)

    coverage = caps.get("coverage") or {}
    if not coverage.get("policy") and not caps.get("coverage_policy"):
        problems.append(f"{sid}: 缺少 coverage_policy，无法解释哪些论点不立卡")
    not_carded = set()
    for item in coverage.get("not_carded") or []:
        aid = item.get("argument_id")
        if aid not in argument_ids:
            problems.append(f"{sid}: not_carded 指向不存在的论点 {aid}")
            continue
        if aid in carded:
            problems.append(f"{sid}: 论点 {aid} 既有卡片又被标为不立卡，口径冲突")
        if not str(item.get("reason") or "").strip():
            problems.append(f"{sid}: 论点 {aid} 标为不立卡但没有理由")
        not_carded.add(aid)

    missing = sorted(argument_ids - carded - not_carded)
    if missing:
        problems.append(f"{sid}: {len(missing)} 条论点既无卡片也未说明: {', '.join(missing)}")
    extra = sorted((carded | not_carded) - argument_ids)
    if extra:
        problems.append(f"{sid}: 覆盖表包含资产中不存在的论点: {', '.join(extra)}")

    summary = {
        "arguments": len(argument_ids),
        "carded": len(carded & argument_ids),
        "not_carded": len(not_carded & argument_ids),
        "ratio": round(len(carded & argument_ids) / len(argument_ids), 3) if argument_ids else 0.0,
    }
    return bound, summary, orphan_cards

def corpus_for(results_dir: Path) -> Dict[str, str]:
    texts: Dict[str, str] = {}
    for manifest in sorted(results_dir.glob("extracted/*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        source_id = data.get("source_id")
        if not source_id:
            continue
        parts = []
        for path in sorted(manifest.parent.glob("content*.md")):
            parts.append(path.read_text(encoding="utf-8"))
        texts[source_id] = "\n".join(parts)
    return texts

def card_text(card: Dict) -> str:
    fields = []
    for key in ("name", "trigger", "do_not_trigger", "procedure", "prerequisites", "boundaries", "failure_modes"):
        value = card.get(key)
        if isinstance(value, list):
            fields.extend(str(item) for item in value)
        elif value:
            fields.append(str(value))
    return "\n".join(fields)

def overlap_ratio(text: str, corpus: str) -> float:
    if len(text) < WINDOW:
        return 0.0
    windows = [text[i : i + WINDOW] for i in range(0, len(text) - WINDOW + 1, STRIDE)]
    if not windows:
        return 0.0
    hits = sum(1 for window in windows if window in corpus)
    return hits / len(windows)

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packs-dir", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, default=None)
    parser.add_argument("--no-refs", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    problems: List[str] = []
    report = {"packs": [], "problems": problems}
    has_assets = bool(args.results_dir and asset_files(args.results_dir))
    corpus = corpus_for(args.results_dir) if (args.results_dir and not args.no_refs) else {}
    markers: Dict[str, tuple] = {}
    if args.results_dir and not args.no_refs:
        for sid, content_path in verify_refs.load_content_map(args.results_dir).items():
            markers[sid] = verify_refs.build_markers(content_path.read_text(encoding="utf-8"))
            for extra in sorted(content_path.parent.glob("content.*.md")):
                extra_markers = verify_refs.build_markers(extra.read_text(encoding="utf-8"))
                markers[sid] = (
                    markers[sid][0] | extra_markers[0],
                    markers[sid][1] | extra_markers[1],
                    markers[sid][2] + "\n" + extra_markers[2],
                )

    packs: List[Dict] = []
    for book_dir in sorted(args.packs_dir.iterdir()):
        if not book_dir.is_dir() or not re.match(r"^S\d{3}$", book_dir.name):
            continue
        caps_path = book_dir / "capabilities.json"
        if caps_path.is_file():
            packs.append({"dir": book_dir, "caps": load_caps(book_dir)})
    all_ids = {card["id"] for pack in packs for card in pack["caps"]["cards"]}

    for pack in packs:
        book_dir = pack["dir"]
        caps = pack["caps"]
        sid = caps["source_id"]
        cards = caps["cards"]
        ids = {card["id"] for card in cards}
        entry = {"source_id": sid, "cards": len(cards), "max_overlap": 0.0, "missing_refs": [], "skill_lines": 0,
                 "refs_verified": sid in markers, "asset_bound": False, "asset_sha256": caps.get("asset_sha256"),
                 "argument_coverage": None, "orphan_cards": []}

        skill_path = book_dir / "SKILL.md"
        if not skill_path.is_file():
            problems.append(f"{sid}: 缺少 SKILL.md（先跑 build_pack.py）")
        else:
            entry["skill_lines"] = len(skill_path.read_text(encoding="utf-8").splitlines())
            if entry["skill_lines"] > MAX_SKILL_LINES:
                problems.append(f"{sid}: SKILL.md {entry['skill_lines']} 行，超过 {MAX_SKILL_LINES} 行上限")

        if has_assets:
            bound, coverage_summary, orphan_cards = check_binding(sid, caps, cards, args.results_dir, problems)
            entry["asset_bound"] = bound
            entry["argument_coverage"] = coverage_summary
            entry["orphan_cards"] = orphan_cards

        for card in cards:
            if not card.get("evidence_refs"):
                problems.append(f"{card['id']}: 没有 evidence_refs")
            if len(card.get("evidence_refs", [])) < 2:
                problems.append(f"{card['id']}: 证据锚点少于 2 条")
            for related in card.get("related", []):
                if related not in all_ids:
                    problems.append(f"{card['id']}: related 指向不存在的卡片 {related}")
            if markers and sid in markers:
                for ref in card.get("evidence_refs", []):
                    ref_sid = ref.split("#", 1)[0]
                    if ref_sid not in markers or not verify_refs.ref_exists(ref, markers[ref_sid]):
                        entry["missing_refs"].append({"card": card["id"], "ref": ref})
            if corpus.get(sid):
                ratio = overlap_ratio(card_text(card), corpus[sid])
                entry["max_overlap"] = max(entry["max_overlap"], round(ratio, 3))
                if ratio > MAX_OVERLAP_RATIO:
                    problems.append(
                        f"{card['id']}: 原文重叠 {ratio:.1%} 超过 {MAX_OVERLAP_RATIO:.0%}，疑似复制原文"
                    )
        if entry["missing_refs"]:
            problems.append(f"{sid}: {len(entry['missing_refs'])} 条锚点无法解析")
        report["packs"].append(entry)

    print(f"packs={len(report['packs'])} problems={len(problems)}")
    for entry in report["packs"]:
        cov = entry.get("argument_coverage")
        cov_text = f"{cov['carded']}/{cov['arguments']}={cov['ratio']:.0%}" if cov else "n/a"
        print(
            f"  {entry['source_id']}: cards={entry['cards']} skill_lines={entry['skill_lines']} "
            f"max_overlap={entry['max_overlap']:.1%} missing_refs={len(entry['missing_refs'])} "
            f"refs_verified={entry['refs_verified']} asset_bound={entry['asset_bound']} coverage={cov_text} "
            f"orphan_cards={len(entry['orphan_cards'])}"
        )
    for problem in problems:
        print(f"  ! {problem}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0 if not problems else 1

if __name__ == "__main__":
    raise SystemExit(main())
