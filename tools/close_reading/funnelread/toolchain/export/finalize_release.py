#!/usr/bin/env python3
"""发布原子化：把资产、Markdown、质量报告和源 manifest 绑成 release。

`revise_asset` 只生成 candidate；本脚本负责“发布事务”：

1. 校验 schema、资产/Markdown 哈希、交付投影与快照一致；
2. 校验 reading-contract / asset-quality / report-consistency / checks-summary；
3. 写 `reanalysis/releases/<source_id>/<version>.json`，绑定所有哈希；
4. 只有显式 `--promote` 才原子更新 `best.json`，避免 JSON 改了、MD/质量报告没跟上。

默认拒绝覆盖已有 release；`--force` 才允许重写。它不改写 Markdown 正文。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.validate_output import validate_document  # noqa: E402
from lib.asset_metrics import build_metrics, find_extract_dir  # noqa: E402


def sha256(path: Path) -> str:
    """唯一实现：lib.asset_metrics -> funnelread.core.store（大写、流式）。"""
    import sys
    for _parent in Path(__file__).resolve().parents:
        if (_parent / "lib" / "asset_metrics.py").is_file():
            if str(_parent) not in sys.path:
                sys.path.insert(0, str(_parent))
            break
    from lib.asset_metrics import sha256_file
    return sha256_file(path)

def read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def default_toolchain() -> str:
    """默认 toolchain 取仓库当前版本，避免发布记录里留着几个版本前的旧号。"""
    pyproject = Path(__file__).resolve().parents[3] / "pyproject.toml"
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    return match.group(1) if match else "unknown"


def repo_relative(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def record(path: Path, repo_root: Path) -> Dict[str, Any]:
    return {"path": repo_relative(path, repo_root), "sha256": sha256(path)}


def find_asset_entry(report: Dict[str, Any], target: Path, key: str = "file") -> Optional[Dict[str, Any]]:
    resolved = str(target.resolve())
    for asset in report.get("assets") or []:
        if str(Path(str(asset.get(key) or "")).resolve()) == resolved:
            return asset
    return None


def load_quality(quality_dir: Path) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for name in (
        "checks-summary",
        "asset-quality",
        "reading-contract",
        "report-consistency",
        "reference-integrity",
        "evidence-relevance",
        "evaluation-report",
    ):
        path = quality_dir / f"{name}.json"
        if path.is_file():
            result[name] = {"path": path, "data": read_json(path)}
    return result


def collect_errors(
    asset: Dict[str, Any],
    asset_path: Path,
    markdown_path: Path,
    delivery_json: Path,
    delivery_md: Path,
    quality: Dict[str, Any],
    repo_root: Path,
    allow_representative_refs: bool,
) -> List[str]:
    errors: List[str] = []
    schema_errors = validate_document(asset)
    errors.extend(f"schema: {item}" for item in schema_errors)

    if not asset_path.is_file():
        errors.append(f"asset 不存在：{asset_path}")
    if not markdown_path.is_file():
        errors.append(f"report 不存在：{markdown_path}")
    if not delivery_json.is_file():
        errors.append(f"delivery JSON 不存在：{delivery_json}")
    elif sha256(delivery_json) != sha256(asset_path):
        errors.append("delivery JSON 与 snapshot 哈希不一致")
    if delivery_md.is_file():
        if sha256(delivery_md) != sha256(markdown_path):
            errors.append("delivery Markdown 与 snapshot 哈希不一致")
    elif (asset.get("metadata") or {}).get("delivery_markdown_required"):
        errors.append(f"delivery Markdown 不存在：{delivery_md}")

    source_id = str((asset.get("metadata") or {}).get("source_ids", [""])[0])
    # 来源目录按类别分租户：先用调用方显式传入的 results-dir，再扫全部类别，
    # 不写死任何具体类别（classics 与 investing 走同一条路径）。
    extract_dir = None
    candidate = quality.get("__results_dir")
    if candidate:
        extract_dir = find_extract_dir(Path(candidate), source_id)
    if extract_dir is None:
        for category in sorted((repo_root / "project").glob("*")):
            if not category.is_dir():
                continue
            extract_dir = find_extract_dir(category, source_id)
            if extract_dir is not None:
                break
    if extract_dir is None:
        errors.append(f"找不到 {source_id} 的 extracted/*/manifest.json")
    else:
        manifest_hash = sha256(extract_dir / "manifest.json")
        contract = (asset.get("metadata") or {}).get("reading_contract") or {}
        expected = str(contract.get("source_manifest_sha256") or "").upper()
        if expected and expected != manifest_hash:
            errors.append("reading_contract.source_manifest_sha256 与 manifest 不一致")

    checks = quality.get("checks-summary")
    if not checks:
        errors.append("缺少 quality/checks-summary.json")
    else:
        summary = checks["data"].get("summary") or {}
        if summary.get("failed") not in (0, None):
            errors.append(f"checks-summary.failed={summary.get('failed')}")
        if checks["data"].get("profile") not in ("standard", "audit"):
            errors.append("checks-summary.profile 必须是 standard 或 audit")

    asset_quality = quality.get("asset-quality")
    if not asset_quality:
        errors.append("缺少 quality/asset-quality.json")
    else:
        entry = find_asset_entry(asset_quality["data"], delivery_json, "file")
        if not entry:
            errors.append("asset-quality 没有覆盖 delivery JSON")
        else:
            critical = [issue for issue in entry.get("issues", []) if issue.get("severity") == "critical"]
            if critical:
                errors.append(f"asset-quality 有 {len(critical)} 个 critical：{critical[0].get('detail')}")

    reading = quality.get("reading-contract")
    if not reading:
        errors.append("缺少 quality/reading-contract.json")
    else:
        entry = find_asset_entry(reading["data"], delivery_json, "file")
        if not entry:
            errors.append("reading-contract 没有覆盖 delivery JSON")
        elif not entry.get("pass"):
            critical = [issue for issue in entry.get("issues", []) if issue.get("severity") == "critical"]
            errors.append(f"reading-contract 未通过：{critical[0].get('detail') if critical else 'unknown'}")

    report = quality.get("report-consistency")
    if not report:
        errors.append("缺少 quality/report-consistency.json")
    else:
        summary = report["data"].get("summary") or {}
        if summary.get("count_mismatch") not in (0, None):
            errors.append(f"report-consistency.count_mismatch={summary.get('count_mismatch')}")
        if summary.get("version_mismatch") not in (0, None):
            errors.append(f"report-consistency.version_mismatch={summary.get('version_mismatch')}")
        if summary.get("projection_mismatch") not in (0, None):
            errors.append(f"report-consistency.projection_mismatch={summary.get('projection_mismatch')}")
        drift = summary.get("reference_drift") or 0
        if drift and not allow_representative_refs:
            errors.append(f"report-consistency.reference_drift={drift}；如 Markdown 只列代表锚点，显式加 --allow-representative-refs")

    integrity = quality.get("reference-integrity")
    if integrity and not (integrity["data"].get("summary") or {}).get("pass"):
        errors.append("reference-integrity 未通过")

    evidence = quality.get("evidence-relevance")
    if evidence:
        summary = evidence["data"].get("summary") or {}
        for key in ("number_mismatch", "possible_contradiction"):
            if summary.get(key) not in (0, None):
                errors.append(f"evidence-relevance.{key}={summary.get(key)}")

    return errors


def build_manifest(
    asset: Dict[str, Any],
    asset_path: Path,
    markdown_path: Path,
    delivery_json: Path,
    delivery_md: Path,
    quality: Dict[str, Any],
    repo_root: Path,
    source_id: str,
    version: str,
    toolchain: str,
    allow_representative_refs: bool,
    results_dir: Path,
    quality_snapshot_dir: Path | None = None,
) -> Dict[str, Any]:
    quality_records = {
        name: record(item["path"], repo_root)
        for name, item in quality.items()
        if isinstance(item, dict) and "path" in item
    }
    # P1-3：quality 报告每次 run_checks 都会重写（带时间戳），因此 release 必须自带
    # 不可变快照；quality_hashes 指向快照目录，check_best_pointer 只复核快照。
    quality_hashes = {}
    if quality_snapshot_dir is not None:
        for item in quality.values():
            if not (isinstance(item, dict) and "path" in item):
                continue
            snap_path = quality_snapshot_dir / item["path"].name
            if snap_path.is_file():
                quality_hashes[repo_relative(snap_path, repo_root)] = sha256(snap_path)
    contract = (asset.get("metadata") or {}).get("reading_contract") or {}
    report_summary = (quality.get("report-consistency") or {}).get("data", {}).get("summary", {})
    checks = (quality.get("checks-summary") or {}).get("data", {})
    extract_dir = find_extract_dir(results_dir, source_id)
    return {
        "schema_version": "1.0",
        "source_id": source_id,
        "version": version,
        "toolchain": toolchain,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "asset": record(asset_path, repo_root),
        "report": record(markdown_path, repo_root),
        "delivery": {
            "json": record(delivery_json, repo_root),
            "markdown": record(delivery_md, repo_root) if delivery_md.is_file() else None,
        },
        "source": {
            "extract_dir": repo_relative(extract_dir, repo_root) if extract_dir else None,
            "manifest_sha256": sha256(extract_dir / "manifest.json") if extract_dir else None,
        },
        "quality": quality_records,
        "quality_hashes": quality_hashes,
        "checks": {
            "profile": checks.get("profile"),
            "summary": checks.get("summary"),
        },
        "reading_contract": {
            "scope": contract.get("scope"),
            "reading_mode": contract.get("reading_mode"),
            "target_chapters": contract.get("target_chapters"),
            "target_themes": contract.get("target_themes"),
            "inherited_from": contract.get("inherited_from"),
        },
        "report_consistency": {
            "count_mismatch": report_summary.get("count_mismatch"),
            "reference_drift": report_summary.get("reference_drift"),
            "version_mismatch": report_summary.get("version_mismatch"),
            "projection_mismatch": report_summary.get("projection_mismatch"),
            "refs_mode": "representative" if allow_representative_refs else "full",
        },
        "limits": [
            "release 绑定资产、Markdown、质量报告与源 manifest 哈希；任一文件变化都会使旧 release 失效。",
            "release 不改写 Markdown 正文；report-v1 由 scripts/render_report.py 生成，版本/哈希/锚点不一致即失败。",
            "引用不全时需显式声明 representative；projection 不允许降级为手写 Markdown。",
        ],
    }


def update_best(
    best_path: Path,
    source_id: str,
    title: str,
    version: str,
    asset_path: Path,
    markdown_path: Path,
    delivery_json: Path,
    delivery_md: Path,
    release_path: Path,
    release_sha: str,
    metrics: Dict[str, Any],
    asset: Dict[str, Any],
    quality: Dict[str, Any],
    toolchain: str,
    repo_root: Path,
) -> Dict[str, Any]:
    data = read_json(best_path) if best_path.is_file() else {"books": {}, "quality": {}, "limits": []}
    books = data.setdefault("books", {})
    previous = books.get(source_id, {})
    record_data = previous
    record_data.update(
        {
            "title": title,
            "best_version": version,
            "sha256": {"json": sha256(asset_path), "markdown": sha256(markdown_path)},
            "delivery": {
                "json": repo_relative(delivery_json, repo_root),
                "markdown": repo_relative(delivery_md, repo_root) if delivery_md.is_file() else None,
            },
            "snapshot": {
                "json": repo_relative(asset_path, repo_root),
                "markdown": repo_relative(markdown_path, repo_root),
            },
            "release": repo_relative(release_path, repo_root),
            "release_sha256": release_sha,
            "scope": (asset.get("metadata") or {}).get("reading_contract", {}).get("scope"),
            "reading_mode": (asset.get("metadata") or {}).get("reading_contract", {}).get("reading_mode"),
            "reader_status": (asset.get("metadata") or {}).get("reader_status", "not_tested"),
        }
    )
    record_data["metrics"] = {
        "arguments": metrics["metrics"]["arguments"],
        "themes": metrics["metrics"]["themes"],
        "top_level_refs": metrics["metrics"]["top_level_refs"],
        "evidence_union_refs": metrics["metrics"]["evidence_union_refs"],
        "union_refs": metrics["metrics"]["union_refs"],
        "chapters_cited": metrics["citation_coverage"]["chapters_cited"],
        "chapters_with_text": metrics["citation_coverage"]["chapters_with_text"],
        "citation_coverage": {
            "chapters_cited": metrics["citation_coverage"]["chapters_cited"],
            "chapters_with_text": metrics["citation_coverage"]["chapters_with_text"],
            "cited_ratio": metrics["citation_coverage"]["cited_ratio"],
        },
        "high_confidence": metrics["metrics"]["high_confidence"],
        "medium_confidence": metrics["metrics"]["medium_confidence"],
        "low_confidence": metrics["metrics"]["low_confidence"],
        "statement_types": metrics["metrics"]["statement_types"],
        "section_path_mean_depth": metrics["metrics"]["section_path_mean_depth"],
        "max_argument_similarity": metrics["metrics"]["max_argument_similarity"],
        "argument_budget_limit": metrics["metrics"]["argument_budget_limit"],
        "argument_budget_approved_limit": metrics["metrics"]["argument_budget_approved_limit"],
        "argument_budget_ok": metrics["metrics"]["argument_budget_ok"],
    }
    books[source_id] = record_data
    checks = (quality.get("checks-summary") or {}).get("data", {})
    summary = checks.get("summary") or {}
    data["toolchain"] = toolchain
    data["updated_at"] = datetime.now().date().isoformat()
    data["selection_policy"] = (
        "schema 1.3 + reading contract + reference integrity + evidence relevance + citation coverage + "
        "ref union + statement type + confidence calibration + report consistency + release manifest; "
        "human blind review not yet available"
    )
    quality_section = data.setdefault("quality", {})
    profile = checks.get("profile")
    if profile and summary.get("total"):
        quality_section[profile] = f"{summary.get('passed', 0)}/{summary.get('total')}"
    quality_section["asset_quality_critical"] = 0
    quality_section["report_count_mismatch"] = 0
    quality_section["report_projection_mismatch"] = 0
    # P2-2：质量口径必须带 scope 限定词，避免"audit 20/20"被读成"全书精读质量 20/20"。
    scope = str((asset.get("metadata") or {}).get("reading_contract", {}).get("scope") or "")
    if not scope and asset.get("mode") == "multi":
        scope = "derived"
    scope = scope or "unknown"
    reader_status = str((asset.get("metadata") or {}).get("reader_status") or "not_tested")
    cov = metrics.get("citation_coverage") or {}
    ratio = cov.get("cited_ratio")
    ratio_text = f"{float(ratio) * 100:.2f}%" if isinstance(ratio, (int, float)) else "unknown"
    record_data["quality_label"] = (
        f"工程门禁 {summary.get('passed', 0)}/{summary.get('total')}（{scope}精读，覆盖 {ratio_text}，{reader_status}）"
    )
    record_data["coverage_summary"] = {
        "scope": scope,
        "chapters_cited": cov.get("chapters_cited"),
        "chapters_with_text": cov.get("chapters_with_text"),
        "cited_ratio": ratio,
        "reader_status": reader_status,
    }
    data.setdefault("limits", [])
    for line in (
        "release 由 finalize_release 生成；best 只在 release 校验通过后更新。",
        "reader_status 未标 blind 时，不能对外声称真人盲评通过。",
    ):
        if line not in data["limits"]:
            data["limits"].append(line)
    return data


def snapshot_best(best_path: Path) -> Optional[bytes]:
    """记录编排开始前 best.json 的原始内容；不存在则返回 None。"""
    return best_path.read_bytes() if best_path.is_file() else None


def restore_best(best_path: Path, snapshot: Optional[bytes]) -> None:
    """把 best.json 恢复到快照内容；同样用 os.replace 原子替换。"""
    if snapshot is None:
        if best_path.is_file():
            best_path.unlink()
        return
    best_path.parent.mkdir(parents=True, exist_ok=True)
    temp = best_path.with_name(best_path.name + ".rollback.tmp")
    temp.write_bytes(snapshot)
    os.replace(temp, best_path)


def run_projection(label: str, command: List[str]) -> bool:
    """运行单个投影子进程；失败时输出明确错误并返回 False。"""
    print(f"[orchestrate] {label}: {' '.join(str(part) for part in command)}")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.returncode != 0:
        detail = (result.stderr or "").strip() or "无错误输出"
        print(f"[orchestrate] {label} 失败（returncode={result.returncode}）：{detail}", file=sys.stderr)
        return False
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return True


def _tree_files(root: Path) -> List[Path]:
    root = Path(root)
    if root.is_file():
        return [root]
    if root.is_dir():
        return sorted(p for p in root.rglob("*") if p.is_file())
    return []


def capture_targets(roots: List[Path]) -> Dict[str, Any]:
    """记录投影/发布将要改写的全部文件的原始字节（含"当时不存在"这一事实）。"""
    files: Dict[str, bytes] = {}
    for root in roots:
        for path in _tree_files(root):
            files[str(path)] = path.read_bytes()
    return {"roots": [str(Path(r)) for r in roots], "files": files}


def restore_targets(snapshot: Optional[Dict[str, Any]]) -> None:
    """把投影产物恢复到编排前：删掉新增文件、写回被改写的字节。

    只回滚 best.json 是不够的：report/vault/能力包/交付稿都已被原地改写，
    旧 best 指向的哈希会与磁盘不一致，check_best_pointer / check_vault 继续红。
    """
    if not snapshot:
        return
    known = snapshot.get("files") or {}
    for root in snapshot.get("roots") or []:
        for path in _tree_files(Path(root)):
            if str(path) not in known:
                path.unlink()
    for name, content in known.items():
        path = Path(name)
        if path.is_file() and path.read_bytes() == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".rollback.tmp")
        temp.write_bytes(content)
        os.replace(temp, path)


def packs_dir_for(repo_root: Path, source_id: str) -> Optional[Path]:
    capabilities = sorted((repo_root / "packs").glob(f"*/{source_id}/capabilities.json"))
    if not capabilities:
        return None
    return capabilities[0].parent.parent


def orchestrate_projections(
    results_dir: Path,
    repo_root: Path,
    asset_path: Path,
    report_path: Path,
    source_id: str,
) -> bool:
    """按顺序重投影 report / vault / pack；任一步失败立即返回 False。"""
    scripts = Path(__file__).resolve().parents[1]
    python = sys.executable

    # a. 用 render_report.py 从 asset 重新生成 report（不手写）。
    if not run_projection(
        "report",
        [python, str(scripts / "render_report.py"), "--asset", str(asset_path), "--out", str(report_path)],
    ):
        return False

    # b. 同 results-dir 存在 obsidian/ 时重投影 vault。
    if (results_dir / "obsidian").is_dir():
        if not run_projection(
            "vault",
            [python, str(scripts / "render_vault.py"), "--results-dir", str(results_dir)],
        ):
            return False

    # c. 存在 packs/<category>/<source-id>/capabilities.json 时重投影能力包。
    packs_dir = packs_dir_for(repo_root, source_id)
    if packs_dir is not None:
        if not run_projection(
            "pack",
            [
                python,
                str(scripts / "export" / "build_pack.py"),
                "--packs-dir", str(packs_dir),
                "--results-dir", str(results_dir),
            ],
        ):
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--asset", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--delivery-json", type=Path, default=None)
    parser.add_argument("--delivery-md", type=Path, default=None)
    parser.add_argument("--quality-dir", type=Path, default=None)
    parser.add_argument("--release-dir", type=Path, default=None)
    parser.add_argument("--best", type=Path, default=None)
    parser.add_argument(
        "--toolchain",
        default=default_toolchain(),
        help="记录生产该资产的 FunnelRead 版本；默认取 pyproject.toml 的当前版本",
    )
    parser.add_argument("--promote", action="store_true", help="校验通过后原子更新 best.json")
    parser.add_argument(
        "--orchestrate",
        action="store_true",
        help="发布前先重投影 report/vault/pack，任一步失败则回滚 best.json 并整体失败",
    )
    parser.add_argument("--sync-delivery", action="store_true", help="把 snapshot 复制到 delivery 路径")
    parser.add_argument("--allow-representative-refs", action="store_true", help="Markdown 只列代表锚点时允许引用漂移")
    parser.add_argument("--force", action="store_true", help="允许覆盖已有 release manifest")
    args = parser.parse_args()

    results_dir = args.results_dir.resolve()
    repo_root = results_dir.parent.parent
    quality_dir = (args.quality_dir or results_dir / "quality").resolve()
    release_dir = (args.release_dir or results_dir / "reanalysis" / "releases").resolve()
    best_path = (args.best or results_dir / "reanalysis" / "best.json").resolve()
    asset_path = args.asset.resolve()
    report_path = args.report.resolve()
    if not asset_path.is_file():
        raise SystemExit(f"asset 不存在：{asset_path}")
    if not report_path.is_file() and not args.orchestrate:
        raise SystemExit(f"report 不存在：{report_path}")

    asset = read_json(asset_path)
    metadata = asset.get("metadata") or {}
    source_ids = metadata.get("source_ids") or []
    if args.source_id not in source_ids and not (asset.get("mode") == "multi" and args.source_id == "MULTI"):
        raise SystemExit(f"--source-id={args.source_id} 不在 asset.metadata.source_ids={source_ids}")

    if args.delivery_json is None or args.delivery_md is None:
        if not best_path.is_file():
            raise SystemExit("未给 --delivery-json/--delivery-md，且 best.json 不存在")
        best_data = read_json(best_path)
        book = (best_data.get("books") or {}).get(args.source_id) or {}
        delivery = book.get("delivery") or {}
        args.delivery_json = Path(str(delivery.get("json") or ""))
        args.delivery_md = Path(str(delivery.get("markdown") or ""))
    delivery_json = args.delivery_json.resolve()
    delivery_md = args.delivery_md.resolve()

    best_snapshot: Optional[bytes] = None
    tree_snapshot: Optional[Dict[str, Any]] = None
    release_path = release_dir / args.source_id / f"{args.version}.json"
    quality_snapshot_dir = release_path.parent / f"{args.version}-quality"

    def rollback(reason: str) -> None:
        restore_targets(tree_snapshot)
        restore_best(best_path, best_snapshot)
        print(f"finalize-release 失败：{reason}，best.json 与投影产物已回滚", file=sys.stderr)

    if args.orchestrate:
        best_snapshot = snapshot_best(best_path)
        targets: List[Path] = [report_path, release_path, quality_snapshot_dir]
        if (results_dir / "obsidian").is_dir():
            targets.append(results_dir / "obsidian")
        packs_dir = packs_dir_for(repo_root, args.source_id)
        if packs_dir is not None:
            targets.append(packs_dir)
        if args.sync_delivery:
            targets.extend([delivery_json, delivery_md])
        tree_snapshot = capture_targets(targets)
        if not orchestrate_projections(results_dir, repo_root, asset_path, report_path, args.source_id):
            rollback("投影编排未完成")
            return 1
        if not report_path.is_file():
            rollback(f"重投影未生成 report：{report_path}")
            return 1

    if args.sync_delivery:
        delivery_json.parent.mkdir(parents=True, exist_ok=True)
        delivery_md.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(asset_path, delivery_json)
        shutil.copy2(report_path, delivery_md)

    quality = load_quality(quality_dir)
    quality["__results_dir"] = results_dir
    errors = collect_errors(
        asset,
        asset_path,
        report_path,
        delivery_json,
        delivery_md,
        quality,
        repo_root,
        args.allow_representative_refs,
    )
    if errors:
        if args.orchestrate:
            rollback("校验未通过")
        print("finalize-release 失败：", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    quality.pop("__results_dir", None)
    if release_path.exists() and not args.force:
        if args.orchestrate:
            rollback("release 已存在")
        print(f"release 已存在：{release_path}；如需重写加 --force", file=sys.stderr)
        return 2
    # P1-3：把质量报告快照写进 release 目录，作为不可变的历史证据。
    quality_snapshot_dir.mkdir(parents=True, exist_ok=True)
    for item in quality.values():
        if isinstance(item, dict) and "path" in item:
            src = item["path"]
            if src.is_file():
                shutil.copy2(src, quality_snapshot_dir / src.name)

    manifest = build_manifest(
        asset,
        asset_path,
        report_path,
        delivery_json,
        delivery_md,
        quality,
        repo_root,
        args.source_id,
        args.version,
        args.toolchain,
        args.allow_representative_refs,
        results_dir,
        quality_snapshot_dir,
    )
    release_path.parent.mkdir(parents=True, exist_ok=True)
    temp = release_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(temp, release_path)
    release_sha = sha256(release_path)
    print(f"release={release_path} sha256={release_sha}")

    if args.promote:
        try:
            metrics = build_metrics(asset, results_dir)
            updated = update_best(
                best_path,
                args.source_id,
                str(metadata.get("title") or ""),
                args.version,
                asset_path,
                report_path,
                delivery_json,
                delivery_md,
                release_path,
                release_sha,
                metrics,
                asset,
                quality,
                args.toolchain,
                repo_root,
            )
            best_path.parent.mkdir(parents=True, exist_ok=True)
            temp_best = best_path.with_suffix(".json.tmp")
            temp_best.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            os.replace(temp_best, best_path)
        except BaseException:
            if args.orchestrate:
                rollback("promote 阶段异常")
            raise
        print(f"best={best_path} promoted {args.source_id} {args.version}")
        # vault 的 manifest 与书笔记绑定 best.json / release 哈希：promote 之后
        # 必须再投影一次，否则 check_vault 立刻判 "best.json changed"。
        if args.orchestrate and (results_dir / "obsidian").is_dir():
            scripts = Path(__file__).resolve().parents[1]
            if not run_projection(
                "vault(post-promote)",
                [sys.executable, str(scripts / "render_vault.py"), "--results-dir", str(results_dir)],
            ):
                rollback("promote 后 vault 重投影失败")
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
