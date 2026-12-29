#!/usr/bin/env python3
"""Deterministic router for capability packs (no model calls).

为什么需要这个脚本：pack 里 20 多张卡片，如果每轮都让模型自由挑，命中率
没法测、也没法回归。路由器只做一件事：用汉字二元组 + 卡片间 IDF 给
"问题 → 卡片"打分，阈值以下返回 none，命中边界词返回 boundary。
它是可测的基线，不是最终裁判——返回 top-k 供模型复核。

用法：
    python scripts/export/route_pack.py --packs-dir packs/investing --query "看对了却亏钱怎么办"
    python scripts/export/route_pack.py --packs-dir packs/investing --evaluate
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Dict, List, Tuple

DEFAULT_THRESHOLD = 0.10
CJK = re.compile(r"[\u4e00-\u9fff]")


def normalize(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text.lower())


def bigrams(text: str) -> List[str]:
    text = normalize(text)
    chars = list(text)
    grams = ["".join(chars[i : i + 2]) for i in range(len(chars) - 1)]
    return [g for g in grams if CJK.search(g)]


def load_packs(packs_dir: Path) -> Tuple[List[Dict], Dict]:
    cards: List[Dict] = []
    boundaries = {"terms": [], "message": ""}
    for book_dir in sorted(packs_dir.iterdir()):
        if not book_dir.is_dir() or not re.match(r"^S\d{3}$", book_dir.name):
            continue
        caps_path = book_dir / "capabilities.json"
        if not caps_path.is_file():
            continue
        caps = json.loads(caps_path.read_text(encoding="utf-8"))
        for card in caps["cards"]:
            cards.append(
                {
                    "id": card["id"],
                    "name": card["name"],
                    "source_id": caps["source_id"],
                    "title": caps["title"],
                    "text": "\n".join(
                        [card["name"]]
                        + card["trigger"]
                        + card["do_not_trigger"]
                        + card["procedure"]
                        + card["boundaries"]
                        + card["failure_modes"]
                    ),
                }
            )
    boundary_path = packs_dir / "boundaries.json"
    if boundary_path.is_file():
        boundaries = json.loads(boundary_path.read_text(encoding="utf-8"))
    return cards, boundaries


def build_index(cards: List[Dict]) -> Tuple[Dict[str, float], List[Dict]]:
    grams = [bigrams(card["text"]) for card in cards]
    df: Dict[str, int] = {}
    for doc in grams:
        for gram in set(doc):
            df[gram] = df.get(gram, 0) + 1
    n = max(len(cards), 1)
    idf = {gram: math.log((n + 1) / (count + 0.5)) + 1.0 for gram, count in df.items()}
    indexed = []
    for card, doc in zip(cards, grams):
        weights = {}
        for gram in doc:
            weights[gram] = weights.get(gram, 0) + idf.get(gram, 1.0)
        norm = math.sqrt(sum(w * w for w in weights.values())) or 1.0
        indexed.append({"card": card, "weights": weights, "norm": norm})
    return idf, indexed


def score(query: str, entry: Dict, idf: Dict[str, float]) -> float:
    q_weights: Dict[str, float] = {}
    for gram in bigrams(query):
        q_weights[gram] = q_weights.get(gram, 0) + idf.get(gram, 1.0)
    q_norm = math.sqrt(sum(w * w for w in q_weights.values())) or 1.0
    dot = sum(weight * entry["weights"].get(gram, 0.0) for gram, weight in q_weights.items())
    return dot / (q_norm * entry["norm"])


def is_boundary(query: str, boundaries: Dict) -> bool:
    q = normalize(query)
    hits = 0
    for term in boundaries.get("terms", []):
        if normalize(term) in q:
            hits += 1
    return hits >= 1


def route(packs_dir: Path, query: str, top: int = 3, threshold: float = DEFAULT_THRESHOLD) -> Dict:
    cards, boundaries = load_packs(packs_dir)
    idf, indexed = build_index(cards)
    ranked = sorted(
        ({"id": e["card"]["id"], "name": e["card"]["name"], "source_id": e["card"]["source_id"],
          "score": round(score(query, e, idf), 4)} for e in indexed),
        key=lambda item: item["score"],
        reverse=True,
    )[:top]
    if is_boundary(query, boundaries):
        return {"kind": "boundary", "query": query, "message": boundaries.get("message", ""), "ranked": ranked}
    best = ranked[0]["score"] if ranked else 0.0
    if best < threshold:
        return {"kind": "none", "query": query, "threshold": threshold, "ranked": ranked}
    return {"kind": "card", "query": query, "card": ranked[0]["id"], "ranked": ranked}


def evaluate(packs_dir: Path, threshold: float) -> int:
    prompts = json.loads((packs_dir / "trigger-prompts.json").read_text(encoding="utf-8"))["prompts"]
    hits = 0
    for prompt in prompts:
        result = route(packs_dir, prompt["query"], top=3, threshold=threshold)
        if prompt["expect"] == "card":
            allowed = [prompt["card"]] + prompt.get("allow", [])
            ok = result["kind"] == "card" and result["card"] in allowed
        else:
            ok = result["kind"] == prompt["expect"]
        hits += 1 if ok else 0
        print(
            f"{prompt['id']} {'PASS' if ok else 'FAIL'} expect={prompt['expect']} "
            f"got={result['kind']} card={result.get('card', '-')}"
        )
    print(f"hit={hits}/{len(prompts)} threshold={threshold}")
    return 0 if hits >= 7 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packs-dir", type=Path, required=True)
    parser.add_argument("--query", default=None)
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--evaluate", action="store_true")
    args = parser.parse_args()

    if args.evaluate:
        return evaluate(args.packs_dir, args.threshold)
    if not args.query:
        parser.error("--query 或 --evaluate 必填其一")
    result = route(args.packs_dir, args.query, top=args.top, threshold=args.threshold)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["kind"] != "none" else 0


if __name__ == "__main__":
    raise SystemExit(main())
