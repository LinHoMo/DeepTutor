#!/usr/bin/env python3
"""校验 best.json 指针：最佳版本哈希必须与交付文件、快照文件一致。

`best.json` 是"哪一版在对外交付"的机器可读记录；只要有人原地改 `single/`
却不更新 best.json，审计就应该发现。没有 best.json 的核心包/临时工作区
视为不适用，不阻断。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.asset_metrics import sha256_file as sha256  # noqa: E402  哈希唯一实现（兼容旧名）
from lib.source_registry import asset_files, resolve_results_path  # noqa: E402


def resolve(raw: str, results_dir: Path) -> Path:
    """只按显式 results-dir 解析（不依赖 cwd）；找不到时返回 results_dir/raw 供报错。"""
    return resolve_results_path(raw, results_dir)


def check_book(source_id: str, record: Dict[str, Any], results_dir: Path) -> Dict[str, Any]:
    issues: List[str] = []
    checked = {}
    for kind in ("json", "markdown"):
        delivery_raw = (record.get("delivery") or {}).get(kind)
        snapshot_raw = (record.get("snapshot") or {}).get(kind)
        expected = (record.get("sha256") or {}).get(kind)
        if not delivery_raw and not expected:
            continue  # 有些资产只有 JSON 指针，不强制要求 Markdown
        if not delivery_raw:
            issues.append(f"{kind}: best.json 缺少 delivery 路径")
            continue
        delivery = resolve(str(delivery_raw), results_dir)
        if not delivery.is_file():
            issues.append(f"{kind}: delivery 不存在 {delivery}")
            continue
        actual = sha256(delivery)
        checked[kind] = {"delivery": str(delivery), "sha256": actual, "expected": expected}
        if expected and actual != str(expected).upper():
            issues.append(f"{kind}: delivery 哈希 {actual} != best.json {expected}")
        if snapshot_raw:
            snapshot = resolve(str(snapshot_raw), results_dir)
            if not snapshot.is_file():
                issues.append(f"{kind}: snapshot 不存在 {snapshot}")
            elif sha256(snapshot) != actual:
                issues.append(f"{kind}: snapshot 与 delivery 内容不一致")

    release_raw = record.get("release")
    if release_raw:
        release_path = resolve(str(release_raw), results_dir)
        if not release_path.is_file():
            issues.append(f"release: 不存在 {release_path}")
        else:
            release = json.loads(release_path.read_text(encoding="utf-8"))
            checked["release"] = {
                "path": str(release_path),
                "sha256": sha256(release_path),
                "expected": record.get("release_sha256"),
            }
            if record.get("release_sha256") and sha256(release_path) != str(record["release_sha256"]).upper():
                issues.append("release: manifest 哈希与 best.json 不一致")
            if str(release.get("source_id")) != source_id:
                issues.append(f"release: source_id={release.get('source_id')} != {source_id}")
            if str(release.get("version")) != str(record.get("best_version")):
                issues.append(f"release: version={release.get('version')} != best_version={record.get('best_version')}")
            for key in ("asset", "report"):
                item = release.get(key) or {}
                path = resolve(str(item.get("path") or ""), results_dir)
                if not path.is_file():
                    issues.append(f"release.{key}: 文件不存在 {path}")
                elif sha256(path) != str(item.get("sha256") or "").upper():
                    issues.append(f"release.{key}: 哈希与 manifest 不一致")
            delivery = release.get("delivery") or {}
            for kind, item in delivery.items():
                if not item:
                    continue
                path = resolve(str(item.get("path") or ""), results_dir)
                if not path.is_file():
                    issues.append(f"release.delivery.{kind}: 文件不存在 {path}")
                elif sha256(path) != str(item.get("sha256") or "").upper():
                    issues.append(f"release.delivery.{kind}: 哈希与 manifest 不一致")
    return {"source_id": source_id, "best_version": record.get("best_version"), "checked": checked, "issues": issues, "pass": not issues}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--best", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--require-best",
        action="store_true",
        help="P1-2：audit 档要求 best.json 必须存在；缺失即失败（core/临时工作区不传此参数）。",
    )
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    best_path = args.best or results_dir / "reanalysis" / "best.json"
    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results_dir": str(results_dir),
        "best": str(best_path),
        "applicable": best_path.is_file(),
        "books": [],
    }
    if best_path.is_file():
        data = json.loads(best_path.read_text(encoding="utf-8"))
        for source_id, record in sorted((data.get("books") or {}).items()):
            report["books"].append(check_book(source_id, record, results_dir))
    else:
        report["note"] = "未找到 best.json，视为不适用（核心包/临时工作区）"

    # P1-2：release 内 quality 哈希复核——只校验签名级哈希，不重跑质量检查。
    for book in report["books"]:
        record = (data.get("books") or {}).get(book["source_id"], {}) if best_path.is_file() else {}
        release_raw = record.get("release")
        if not release_raw:
            continue
        release_path = resolve(str(release_raw), results_dir)
        if not release_path.is_file():
            continue
        release = json.loads(release_path.read_text(encoding="utf-8"))
        quality_hashes = release.get("quality_hashes") or {}
        # 旧格式：quality_hashes 指向可变的 quality/ 实时目录（会随 run_checks 重写），
        # 不能作为不可变证据，视为 legacy 跳过。新格式指向 releases/<sid>/<v>-quality/ 快照。
        legacy_hashes = any("/quality/" in str(name) and "-quality/" not in str(name) for name in quality_hashes)
        if legacy_hashes:
            book.setdefault("notes", []).append("legacy quality hashes point to mutable quality/; skipped")
            quality_hashes = {}
        for name, expected in quality_hashes.items():
            qpath = resolve(str(name), results_dir)
            if not qpath.is_file():
                book["issues"].append(f"release.quality_hashes[{name}]: 文件不存在")
            elif sha256(qpath) != str(expected).upper():
                book["issues"].append(f"release.quality_hashes[{name}]: 哈希与 release 不一致")
            book.setdefault("quality_hashes_checked", {})[name] = str(expected).upper()
        book["pass"] = not book["issues"]

    report["summary"] = {
        "books": len(report["books"]),
        "failed": sum(1 for book in report["books"] if not book["pass"]),
        "applicable": report["applicable"],
    }
    output = args.output or results_dir / "quality" / "best-pointer.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"best-pointer: applicable={report['applicable']} books={report['summary']['books']} failed={report['summary']['failed']} -> {output}")
    for book in report["books"]:
        for issue in book["issues"]:
            print(f"FAILED {book['source_id']}: {issue}")
    failed = report["summary"]["failed"]
    has_assets = bool(asset_files(results_dir))
    if args.require_best and has_assets and not best_path.is_file():
        print(f"FAILED: --require-best 要求 best.json 存在（工作区有可交付资产）：{best_path}")
        failed = max(1, failed)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
