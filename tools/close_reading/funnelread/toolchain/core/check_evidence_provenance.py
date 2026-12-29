#!/usr/bin/env python3
"""核对"质量信号"的证据来源：黄金集 grading、盲评/交叉验证记录、reader_status 一致性。

0.13.0：阻止自证闭环。0.13.1：新增 model_blind 中间等级——隔离上下文的模型交叉验证，
比 selftest 更独立（答题/判卷 agent 互相隔离且不见生成过程），但仍不是真人盲评。

证据等级阶梯（低→高）：engineering < independent_model < external
- engineering：助手初标/生成者自测，自证闭环内；
- independent_model：隔离模型交叉验证（reader_status=model_blind，记录 reader_type/scorer_type=model_isolated）；
- external：真人标注/真人盲评（reader_status=blind，reader_type=human）。

硬规则：声称更高级别必须有对应类型的记录，且资产哈希匹配、达通过线。

核心包降级口径：`tests/golden/` 不随核心包分发。缺少该目录时，本检查不会崩溃，
也不会把"没有记录"当成通过：凡声称 blind/model_blind 的资产一律降级为
engineering、计 critical 并以非零码退出，报告里写明 `core_package_degraded`。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import asset_files, sha256_file  # noqa: E402

# 兼容出口：旧调用方/测试仍用本模块的 sha256。
sha256 = sha256_file

CORE_DEGRADED_REASON = (
    "核心包不含盲评记录（tests/golden/ 未随包分发），无法核验该 reader_status 声称；"
    "已降级为 engineering，不得对外称语义质量已验证"
)


def eval_grade(golden_path: Path) -> Dict[str, Any]:
    if not golden_path.is_file():
        return {"available": False, "grade": "engineering", "reason": "黄金集报告缺失"}
    report = json.loads(golden_path.read_text(encoding="utf-8"))
    grade = str(report.get("evidence_grade") or "engineering")
    reason = {
        "external": "gold label 全为 human 标注",
        "independent_model": "gold label 由隔离模型独立标注（非真人）",
        "engineering": "助手初标或未用独立真值表",
    }.get(grade, "未知证据等级")
    return {
        "available": True,
        "grade": grade,
        "gold_label_source": report.get("gold_label_source"),
        "degraded": bool(report.get("degraded")),
        "all_annotations_human": bool(report.get("all_annotations_human")),
        "all_annotations_model_isolated": bool(report.get("all_annotations_model_isolated")),
        "reason": reason,
    }


def blind_record(skill_root: Path, source_id: str) -> Dict[str, Any]:
    path = skill_root / "tests" / "golden" / "blind" / f"{source_id}.json"
    if not path.is_file():
        return {"available": False, "pass": False, "reason": f"缺少盲评记录 {path}"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"available": True, "pass": False, "reason": f"盲评记录解析失败：{exc}"}
    return {
        "available": True,
        "pass": bool(data.get("pass")),
        "reader_type": str(data.get("reader_type") or "unspecified"),
        "scorer_type": str(data.get("scorer_type") or "unspecified"),
        "reader_code": data.get("reader_code"),
        "reviewed_at": data.get("reviewed_at"),
        "correct_count": data.get("correct_count"),
        "not_toc_count": data.get("not_toc_count"),
        "asset_sha256": str(data.get("asset_sha256") or ""),
        "evidence_grade": str(data.get("evidence_grade") or "engineering"),
        "reason": "盲评/交叉验证记录存在" if data.get("pass") else "记录 pass=false",
    }


def core_package_missing_golden(skill_root: Path) -> bool:
    """核心包判据：tests/golden/ 整个目录不存在（不是"某本书缺记录"）。"""
    return not (skill_root / "tests" / "golden").is_dir()


def degraded_blind_record(status: str) -> Dict[str, Any]:
    return {
        "available": False,
        "pass": False,
        "degraded": True,
        "reader_type": "unverifiable",
        "scorer_type": "unverifiable",
        "reason": f"reader_status={status}：{CORE_DEGRADED_REASON}",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--skill-root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    skill_root = (args.skill_root or Path(__file__).resolve().parents[3]).resolve()
    results_dir = args.results_dir.resolve()
    golden_path = results_dir / "quality" / "golden-agreement.json"
    grade = eval_grade(golden_path)
    core_degraded = core_package_missing_golden(skill_root)
    if core_degraded:
        grade = dict(grade)
        grade["core_package_degraded"] = True
        grade["reason"] = (
            str(grade.get("reason") or "")
            + "；核心包不含 tests/golden/，盲评/交叉验证记录无法核验"
        ).lstrip("；")

    assets: List[Dict[str, Any]] = []
    critical: List[str] = []
    degraded_claims: List[str] = []
    for path in asset_files(results_dir):
        if path.parent.name != "single":
            # 盲评记录按单书 source_id 归档；multi 是派生层，不参与证据等级声称。
            continue
        asset = json.loads(path.read_text(encoding="utf-8"))
        metadata = asset.get("metadata") or {}
        source_ids = metadata.get("source_ids") or [path.stem[:4]]
        source_id = str(source_ids[0])
        status = str(metadata.get("reader_status") or "not_tested")
        entry: Dict[str, Any] = {
            "file": str(path),
            "source_id": source_id,
            "reader_status": status,
        }
        claimed_grade = (
            "external" if status == "blind" else "independent_model" if status == "model_blind" else "engineering"
        )
        if status in ("blind", "model_blind") and core_degraded:
            record = degraded_blind_record(status)
            entry["blind_record"] = record
            entry["claimed_evidence_grade"] = claimed_grade
            critical.append(f"{source_id}: {record['reason']}")
            degraded_claims.append(source_id)
            entry["evidence_grade"] = "engineering"
            assets.append(entry)
            continue
        if status in ("blind", "model_blind"):
            record = blind_record(skill_root, source_id)
            entry["blind_record"] = record
            if not record["available"] or not record["pass"]:
                critical.append(f"{source_id}: reader_status={status} 但 {record['reason']}")
            else:
                # 类型与声称的等级必须匹配：blind=真人，model_blind=隔离模型。
                expected_reader_type = "human" if status == "blind" else "model_isolated"
                if record["reader_type"] != expected_reader_type:
                    critical.append(
                        f"{source_id}: reader_status={status} 要求 reader_type={expected_reader_type}，"
                        f"实际 {record['reader_type']}（不得用模型交叉验证冒充真人盲评）"
                    )
                if status == "model_blind" and record["scorer_type"] != "model_isolated":
                    critical.append(f"{source_id}: model_blind 要求判卷也隔离（scorer_type=model_isolated）")
                expected = str(record.get("asset_sha256") or "").upper()
                actual = sha256(path)
                if expected and expected != actual:
                    critical.append(f"{source_id}: 记录的资产哈希已过期（{expected[:8]} != {actual[:8]}）")
                if (record.get("correct_count") or 0) < 4 or (record.get("not_toc_count") or 0) < 3:
                    critical.append(f"{source_id}: 未达通过线（4/5 正确、3/5 非目录可答）")
        else:
            entry["blind_record"] = {"available": False, "reason": f"reader_status={status}，未声称盲评"}
        entry["evidence_grade"] = (
            "external" if status == "blind" else "independent_model" if status == "model_blind" else "engineering"
        )
        assets.append(entry)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "skill_root": str(skill_root),
        "golden": grade,
        "core_package_degraded": core_degraded,
        "assets": assets,
        "summary": {
            "critical": len(critical),
            "engineering_only": sum(1 for a in assets if a.get("evidence_grade") == "engineering"),
            "independent_model": sum(1 for a in assets if a.get("evidence_grade") == "independent_model" and a["blind_record"].get("pass")),
            "external_evidence": sum(1 for a in assets if a["reader_status"] == "blind" and a["blind_record"].get("pass")),
            "unverifiable_claims": len(degraded_claims),
        },
        "critical_details": critical,
        "note": (
            "本检查保证'声称更高证据等级必有对应类型记录'：blind=真人(external)，"
            "model_blind=隔离模型交叉验证(independent_model)。脚本不能替真人做盲评，"
            "golden.grade=engineering 时不得对外称语义质量已验证。"
        ),
    }
    if core_degraded:
        report["degradation"] = {
            "kind": "core_package_without_blind_records",
            "missing_path": str(skill_root / "tests" / "golden"),
            "reason": CORE_DEGRADED_REASON,
            "affected_source_ids": degraded_claims,
            "verdict": "degraded_fail" if degraded_claims else "degraded_not_applicable",
            "policy": (
                "核心包不含盲评记录：未声称盲评的资产不受影响；声称 blind/model_blind 的资产"
                "一律降级为 engineering 并计 critical（非零退出），不得当作通过。"
                "需要核验请在完整仓库运行，或补交对应记录。"
            ),
        }
        report["note"] += " 核心包降级：tests/golden/ 缺失，盲评声称无法核验，已按 engineering 处理。"
    output = args.output or results_dir / "quality" / "evidence-provenance.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        f"evidence-provenance: grade={grade['grade']} critical={len(critical)} "
        f"core_degraded={core_degraded} -> {output}"
    )
    if core_degraded:
        print(
            "DEGRADED 核心包不含盲评记录（tests/golden/ 未随包分发）："
            f"{len(degraded_claims)} 条 reader_status 声称无法核验，已降级为 engineering"
            + ("并计 critical。" if degraded_claims else "（本次无声称，不适用）。")
        )
    for line in critical:
        print(f"FAILED {line}")
    return 1 if critical else 0


if __name__ == "__main__":
    raise SystemExit(main())
