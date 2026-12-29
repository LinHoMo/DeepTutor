#!/usr/bin/env python3
"""Score the labelled golden set against verify_evidence, and report agreement.

为什么需要这个脚本：``verify_evidence`` 的加权覆盖率只是代理指标，没有人工
标注就无法说明"低分是不是误伤、高分是不是放水"。本脚本把
``tests/golden/claims-golden.json`` 的**标注**与 ``verify_evidence`` 的**评分**
对齐，输出一致率与假阴性/假阳性。

0.13.0 起做两处隔离（断开自证闭环）：

1. **真值来源物理隔离**：gold label 从独立的 ``--anchor-map`` 文件读取
   （``tests/golden/anchor-claim-map.json``），评分函数与标注数据不再同源。
   未提供 ``--anchor-map`` 时退回旧的 ``claims-golden.json`` 内嵌 label，
   但报告会标 ``degraded=true``。
2. **证据等级显式化**：报告带 ``gold_label_source`` / ``evidence_grade``。
   只要标注者不是 ``human``，`agreement` 字段改名为
   ``provisional_agreement``，且**不得**被发布链写入 best.json 的 quality。
   这防止"助手初标 + 同一套代码自评"被当成独立质量证明。

标注口径：``明确支持``/``部分支持`` 视为"有依据"，``不支持`` 视为"无依据"，
``无法判断`` 不计入一致率。

用法：
    python scripts/export/evaluate_golden.py --results-dir project/investing \
        --golden tests/golden/claims-golden.json \
        --anchor-map tests/golden/anchor-claim-map.json \
        --output project/investing/quality/golden-agreement.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import verify_evidence

SUPPORTED_LABELS = {"明确支持", "部分支持"}
UNSUPPORTED_LABELS = {"不支持"}
SKIP_LABELS = {"无法判断", ""}


def normalize(path: str) -> str:
    return path.replace("\\", "/")


def load_anchor_map(path: Path | None) -> Dict[str, str]:
    """独立真值表：claim_id -> label。与评分实现物理隔离。"""
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(item["id"]): str(item.get("label", "")) for item in data.get("items", [])}


def annotate_provenance(golden: Dict) -> tuple[str, str, bool, bool]:
    """返回 (gold_label_source, evidence_grade, all_human, all_isolated)。

    证据阶梯：external(全 human) > independent_model(全 model_isolated) > engineering(助手初标/混标)。
    混标一律降级 engineering，避免用少量 human 标注给整体背书。
    """
    all_human = True
    all_isolated = True
    sources = set()
    for item in golden.get("items", []):
        annotator = str(item.get("annotator") or "unspecified")
        sources.add(annotator)
        if annotator != "human":
            all_human = False
        if annotator != "model_isolated":
            all_isolated = False
    source = "+".join(sorted(sources)) if sources else "unspecified"
    if all_human:
        grade = "external"
    elif all_isolated and sources and sources != {"unspecified"}:
        grade = "independent_model"
    else:
        grade = "engineering"
    return source, grade, all_human, all_isolated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--golden", type=Path, required=True)
    parser.add_argument("--anchor-map", type=Path, default=None, help="独立真值表；缺省时退回内嵌 label 并标 degraded")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--threshold", type=float, default=0.15)
    args = parser.parse_args()

    content_map: Dict[str, tuple] = {}
    idf_map: Dict[str, Dict[str, float]] = {}
    for manifest in sorted(args.results_dir.glob("extracted/*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        source_id = data.get("source_id")
        if not source_id:
            continue
        paragraphs = verify_evidence.load_paragraphs(manifest.parent / "content.md")
        content_map[source_id] = paragraphs
        idf_map[source_id] = verify_evidence.build_idf(paragraphs[0])

    golden = json.loads(args.golden.read_text(encoding="utf-8"))
    anchor_labels = load_anchor_map(args.anchor_map)
    degraded = not anchor_labels
    # 证据等级反映实际生效的真值来源：有独立真值表就用它的 annotator，否则退回 golden 内嵌标注。
    if degraded:
        provenance_source = golden
    else:
        provenance_source = json.loads(args.anchor_map.read_text(encoding="utf-8"))
    gold_label_source, evidence_grade, all_human, all_isolated = annotate_provenance(provenance_source)
    if degraded:
        gold_label_source = f"embedded:{gold_label_source}"

    rows: List[Dict] = []
    for item in golden["items"]:
        refs = item.get("refs") or []
        sid = refs[0].split("#", 1)[0] if refs else ""
        paragraphs = content_map.get(sid, ({}, {}))
        idf = idf_map.get(sid, {})
        parts = []
        for ref in refs:
            text, _ = verify_evidence.resolve_text(ref, paragraphs[0], paragraphs[1])
            parts.append(text)
        source_text = "\n".join(part for part in parts if part)
        tokens = verify_evidence.tokenize(item["claim"])
        score = verify_evidence.weighted_overlap(tokens, verify_evidence.tokenize(source_text), idf) if tokens and source_text else 0.0
        wanted, missing = verify_evidence.check_numbers(item["claim"], source_text) if source_text else ([], [])
        contradicted, counter_sentence = (
            verify_evidence.possible_contradiction(item["claim"], source_text, tokens) if source_text else (False, "")
        )
        detail = {"score": round(score, 4), "numbers_missing": missing, "contradiction": contradicted}
        item_id = str(item.get("id", ""))
        # 独立真值表优先；缺失时退回内嵌 label（degraded 报告会显式标注）
        label = anchor_labels.get(item_id, str(item.get("label", "")))
        if not source_text:
            rows.append({**item, "gold_label": label, "score": None, "algorithm": "unresolved", "agree": None})
            continue
        algorithm_supported = detail["score"] >= args.threshold and not missing and not contradicted
        if label in SUPPORTED_LABELS:
            agree = algorithm_supported
        elif label in UNSUPPORTED_LABELS:
            agree = not algorithm_supported
        else:
            agree = None
        rows.append(
            {
                **{k: item.get(k) for k in ("id", "source_id", "asset", "location", "claim", "annotator")},
                "gold_label": label,
                "gold_label_source": "anchor_map" if item_id in anchor_labels else "embedded",
                "score": detail["score"],
                "algorithm": "ok" if algorithm_supported else "low",
                "numbers_missing": detail["numbers_missing"],
                "possible_contradiction": detail["contradiction"],
                "contradicting_sentence": counter_sentence,
                "agree": agree,
            }
        )

    counted = [row for row in rows if row["agree"] is not None]
    agree = sum(1 for row in counted if row["agree"])
    false_negative = [row["id"] for row in counted if not row["agree"] and row["gold_label"] in SUPPORTED_LABELS]
    false_positive = [row["id"] for row in counted if not row["agree"] and row["gold_label"] in UNSUPPORTED_LABELS]
    agreement = round(agree / len(counted), 3) if counted else None
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "threshold": args.threshold,
        "gold_label_source": gold_label_source,
        "scorer": "verify_evidence.weighted_overlap + check_numbers + possible_contradiction",
        "evidence_grade": evidence_grade,
        "all_annotations_human": all_human,
        "all_annotations_model_isolated": all_isolated,
        "degraded": degraded,
        "labelled_total": len(rows),
        "counted": len(counted),
        "false_negative_ids": false_negative,
        "false_positive_ids": false_positive,
        "contradiction_flagged_ids": [row["id"] for row in counted if row.get("possible_contradiction")],
        "labels_used": sorted({row["gold_label"] for row in rows}),
        "caveat": (
            "标注与评分已物理隔离。evidence_grade=external（全 human 标注）时 agreement 为外部背书；"
            "independent_model（隔离模型标注）时 agreement 是独立交叉验证信号，强于自证但仍非真人；"
            "engineering（助手初标/未用真值表）时以 provisional_agreement 呈现，不得当作质量证明。"
        ),
        "items": rows,
    }
    if evidence_grade in ("external", "independent_model"):
        report["agreement"] = agreement
        report["agreement_kind"] = evidence_grade
    else:
        report["provisional_agreement"] = agreement
        report["agreement"] = None
    summary = {
        k: report.get(k)
        for k in ("labelled_total", "counted", "agreement", "agreement_kind", "provisional_agreement",
                  "evidence_grade", "gold_label_source", "degraded", "false_negative_ids", "false_positive_ids")
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for row in rows:
        print(f"{row['id']} {row['gold_label'] or '-'} score={row['score']} algo={row['algorithm']} agree={row['agree']}")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"-> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
