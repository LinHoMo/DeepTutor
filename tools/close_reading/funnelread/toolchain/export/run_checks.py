#!/usr/bin/env python3
"""Run the FunnelRead check suite against one results directory.

Usage:
    python scripts/export/run_checks.py --results-dir <results-dir>

核心包只带脚本、不带 ``tests/``。缺少测试目录时自动跳过 unittest，
并在输出里明确提示，避免 core 包在默认第 3 步直接失败。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.source_registry import asset_files, packs_directory  # noqa: E402
from lib.reports import prune_history, snapshot  # noqa: E402  质量报告的历史留存与裁剪

# 单个检查子进程的兜底超时（秒）；可用 FUNNELREAD_CHECK_TIMEOUT 覆盖。
DEFAULT_CHECK_TIMEOUT = 900

def _cache():
    """惰性加载缓存引擎：默认路径不依赖它，核心包缺文件也能跑。"""
    from lib import check_cache  # noqa: PLC0415  可选 --fast 内容寻址缓存

    return check_cache

def child_env() -> Dict[str, str]:
    """子进程统一输出 UTF-8，父进程按 UTF-8 解码。

    中文 Windows 的 locale 是 GBK：不固定子进程输出编码时，日志会乱码；
    反过来若外部设了 PYTHONIOENCODING 而父进程按 locale 解码，reader 线程
    会抛 UnicodeDecodeError 并把 stdout 回收成 None。两端都钉死才稳定。
    """
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return env

def run(
    skill_root: Path,
    command: List[str],
    log_dir: Path | None = None,
    *,
    fast: bool = False,
    results_dir: Path | None = None,
    inputs_digest: str | None = None,
    extra_inputs: List[Path] | None = None,
    timeout: float | None = None,
) -> Dict[str, Any]:
    check_cache = _cache() if fast else None
    cache_key = None
    if fast and results_dir is not None and check_cache is not None:
        cache_key = check_cache.compute_key(
            command, skill_root, results_dir, inputs_digest, extra_inputs
        )
        cached = check_cache.load(results_dir, cache_key)
        if cached is not None:
            return check_cache.restore(cached, command, log_dir)
    if timeout is None:
        try:
            timeout = float(os.environ.get("FUNNELREAD_CHECK_TIMEOUT", DEFAULT_CHECK_TIMEOUT))
        except ValueError:
            timeout = DEFAULT_CHECK_TIMEOUT
    try:
        result = subprocess.run(
            command,
            cwd=skill_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=child_env(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        partial = (exc.stdout or "") + (exc.stderr or "")
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", errors="replace")
        entry = {
            "command": " ".join(command),
            "returncode": 124,
            "ok": False,
            "tail": [f"检查超时（>{timeout:.0f}s），已终止；可用 FUNNELREAD_CHECK_TIMEOUT 调整。"]
            + partial.strip().splitlines()[-5:],
        }
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / f"{_script_name(command)}.log"
            log_path.write_text(partial, encoding="utf-8", newline="\n")
            entry["log"] = str(log_path)
        return entry
    # 子进程输出可能因平台编码被回收为 None；兜底空串，避免拼接崩溃。
    full_output = (result.stdout or "") + (result.stderr or "")
    tail = full_output.strip().splitlines()
    entry: Dict[str, Any] = {
        "command": " ".join(command),
        "returncode": result.returncode,
        "ok": result.returncode == 0,
        "tail": tail[-6:],
    }
    # P4-2：完整输出落盘，避免只留末尾 6 行导致排障信息有损。
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{_script_name(command)}.log"
        log_path.write_text(full_output, encoding="utf-8", newline="\n")
        entry["log"] = str(log_path)
    if fast and results_dir is not None and cache_key is not None and check_cache is not None:
        check_cache.store(results_dir, cache_key, entry, full_output, command)
    return entry

def _script_name(command: List[str]) -> str:
    """从命令里找 .py 脚本名；unittest 这类 -m 命令用模块名兜底。"""
    for i, token in enumerate(command):
        if token.endswith(".py"):
            return Path(token).stem
        if token == "-m" and i + 1 < len(command):
            return command[i + 1].replace(".", "_")
    return "check"

def structural_gate(results_dir: Path) -> Dict[str, Any]:
    """检查"来源链与结构"这类脚本退出码管不到的硬性条件。

    三道门：
    - manifest 必须记录原始书哈希（source_sha256），否则来源不可核对；
    - manifest 必须记录正文层是怎么来的（extraction.backend），否则不可复现；
    - 有正文的章节不得缺页码归属；`page_attribution` 不得为 none（全书页号丢失）；
    - quality 状态不得是 blocked。
    """
    problems: List[str] = []
    manifests = sorted(results_dir.glob("extracted/*/manifest.json"))
    if not manifests:
        problems.append("未找到任何 extracted/*/manifest.json")
    for manifest_path in manifests:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{manifest_path.parent.name}: manifest 无法解析（{type(exc).__name__}），来源链不可核对")
            continue
        source_id = manifest.get("source_id") or manifest_path.parent.name
        if not manifest.get("source_sha256"):
            problems.append(f"{source_id}: manifest 缺少 source_sha256，原始书来源不可核对")
        extraction = manifest.get("extraction") or {}
        if not extraction.get("backend"):
            problems.append(f"{source_id}: manifest 缺少 extraction.backend，正文层来源不可复现")
        if extraction.get("backend") == "vision":
            # 视觉转录不可原样重跑，至少要说清楚"缺什么"和"换引擎会怎样"
            if not extraction.get("provenance_version"):
                problems.append(f"{source_id}: vision 层缺少 provenance_version（未登记可复现性）")
            if not extraction.get("reproducible") and not extraction.get("benchmark"):
                problems.append(f"{source_id}: vision 层不可复现且没有 benchmark 证据（换引擎对照缺失）")
        structure = manifest.get("structure") or {}
        if structure.get("origin") == "model_section_map":
            # 模型切章是显式输入：没有哈希与覆盖声明就无法核对它是否被改过。
            if not structure.get("sha256"):
                problems.append(f"{source_id}: model_section_map 缺少 sha256")
            if structure.get("coverage_complete") is not True:
                problems.append(f"{source_id}: model_section_map 未声明 coverage_complete")
            if not isinstance(structure.get("section_count"), int) or structure["section_count"] < 2:
                problems.append(f"{source_id}: model_section_map 的 section_count 少于 2")
        quality_path = manifest_path.parent / "quality.json"
        if not quality_path.exists():
            problems.append(f"{source_id}: 缺少 quality.json")
            continue
        try:
            quality = json.loads(quality_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{source_id}: quality.json 无法解析（{type(exc).__name__}）")
            continue
        if quality.get("status") == "blocked":
            problems.append(f"{source_id}: quality.status = blocked，存在阻断性问题")
        chapters_without_pages = quality.get("chapters_without_pages") or []
        if chapters_without_pages:
            problems.append(f"{source_id}: {len(chapters_without_pages)} 个有正文的章节缺页码归属")
        attribution = quality.get("page_attribution")
        if attribution is None:
            problems.append(f"{source_id}: quality 缺少 page_attribution 字段（无法区分'没缺页号'与'页号全丢'）")
        elif attribution == "none":
            problems.append(f"{source_id}: page_attribution = none，全书没有页号，无法回原页核对")
    return {
        "command": "structural gate: manifest provenance + quality fields (page_attribution)",
        "returncode": 1 if problems else 0,
        "ok": not problems,
        "tail": problems if problems else ["来源链与结构检查通过"],
    }

def _total_pages(results_dir: Path) -> int:
    """取扫描件总页数：manifest.source_pages 之和（EPUB 无页数则不计）。"""
    total = 0
    for path in sorted((results_dir / "extracted").glob("*/manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pages = data.get("source_pages")
        if isinstance(pages, int):
            total += pages
    return total

def empty_asset_gate(level: int, assets: List[Path], allow_empty: bool) -> Dict[str, Any] | None:
    """standard/audit 不能在零资产目录上给出“全绿”。

    CI 的历史夹具只验证门禁可跑，没有 single/ 资产；那种场景必须显式
    传 --allow-empty-assets，把“这是结构冒烟”写进命令，而不是让
    21/21 看起来像通过了一次真实资产审计。
    """
    if level >= 1 and not assets and not allow_empty:
        return {
            "command": "asset-presence",
            "returncode": 1,
            "ok": False,
            "tail": [
                "standard/audit 档要求至少 1 个 single/ 或 multi/ 资产。",
                "空目录只做结构冒烟时必须显式传 --allow-empty-assets。",
            ],
        }
    return None

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=None)
    parser.add_argument("--python", default=sys.executable, help="Python interpreter used to run checks")
    parser.add_argument("--skip-regression", action="store_true")
    parser.add_argument(
        "--allow-empty-assets",
        action="store_true",
        help="允许 standard/audit 在零资产目录上只做结构冒烟（CI 夹具用）",
    )
    parser.add_argument(
        "--profile",
        choices=("core", "standard", "audit"),
        default="standard",
        help="core=契约/引用/数字；standard=+覆盖与结构；audit=+摄取审计与能力包（默认 standard）",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="启用内容寻址缓存：命中时复用检查结果与输出 JSON；默认关闭，行为与原先一致",
    )
    parser.add_argument(
        "--history-keep",
        type=int,
        default=20,
        help="quality/history 每类最多保留几份（默认 20；0 表示不裁剪）。release 里的不可变快照不受影响",
    )
    args = parser.parse_args()

    skill_root = Path(__file__).resolve().parents[3]
    results_dir = args.results_dir or Path(os.environ.get("FUNNELREAD_RESULTS", ""))
    if not str(results_dir):
        raise SystemExit("请提供 --results-dir，或设置 FUNNELREAD_RESULTS 指向本机工作区。")
    results_dir = results_dir.resolve()
    if not results_dir.is_dir():
        raise SystemExit(f"结果目录不存在：{results_dir}")

    python = args.python
    scripts = skill_root / "funnelread" / "toolchain"
    checks: List[Dict[str, Any]] = []
    levels = {"core": 0, "standard": 1, "audit": 2}
    level = levels[args.profile]
    inputs_digest = _cache().inputs_hash(skill_root, results_dir) if args.fast else None

    quality = results_dir / "quality"
    quality.mkdir(parents=True, exist_ok=True)
    log_dir = quality / "logs"

    def add(command: List[str], tier: int, extra_inputs: List[Path] | None = None) -> None:
        if level >= tier:
            checks.append(
                run(
                    skill_root,
                    command,
                    log_dir,
                    fast=args.fast,
                    results_dir=results_dir,
                    inputs_digest=inputs_digest,
                    extra_inputs=extra_inputs,
                )
            )

    tests_dir = skill_root / "tests"
    if tests_dir.is_dir():
        add(
            [python, "-m", "unittest", "discover", "-s", str(tests_dir), "-p", "test_*.py", "-v"],
            0,
        )
    else:
        print("提示：未找到 tests/，跳过 unittest；核心包只跑资产契约、引用与证据检查。")

    assets = asset_files(results_dir)  # 唯一实现：lib.source_registry
    empty_gate = empty_asset_gate(level, assets, args.allow_empty_assets)
    if empty_gate:
        checks.append(empty_gate)
    for asset in assets:
        add([python, str(scripts / "core" / "validate_output.py"), str(asset)], 0)

    # 章节简报是可选中间层；存在就必须过契约与引用对账，不能"写了但没人验"。
    for brief in sorted((results_dir / "briefs").glob("*.json")):
        add(
            [python, str(scripts / "core" / "validate_output.py"), "--brief", str(brief), "--results-dir", str(results_dir)],
            0,
        )

    # 新建 results-dir 时 quality/ 可能还不存在；各检查脚本的产物都落在这里
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snapshot(quality, f"pre-{stamp}")
    if args.history_keep > 0:
        prune_history(quality, args.history_keep)
    # R6：audit 档要求引文与锚点匹配（mismatch=0）——引错地方是确定性错误，
    # 与数字不符同级。core/standard 只出报告，避免旧资产一次性变红。
    refs_cmd = [
        python,
        str(scripts / "core" / "verify_refs.py"),
        "--results-dir", str(results_dir),
        "--output", str(quality / "reference-integrity.json"),
    ]
    if level >= 2:
        refs_cmd.extend(["--max-mismatch", "0"])
    add(refs_cmd, 0)
    evidence_cmd = [
        python,
        str(scripts / "core" / "verify_evidence.py"),
        "--results-dir",
        str(results_dir),
        "--output",
        str(quality / "evidence-relevance.json"),
        "--max-low-rate",
        "0.2",
    ]
    # P1-1：standard/audit 档把数字不符与疑似矛盾升级为阻断；core 档维持宽松口径。
    if level >= 1:
        evidence_cmd.extend(["--max-number-mismatch", "0", "--max-contradiction", "0"])
    # R5 软门禁：audit 档加论点级无关锚点占比上限。真实书实测 0.25（investing）、
    # 0.0（classics），上限定 0.5 只抓系统性恶化——无关判定多为改写/部分支撑的
    # 度量边界（8 样本人工判定：真实夹带 0），不逐条阻断。
    if level >= 2:
        evidence_cmd.extend(["--max-unrelated-rate", "0.5"])
    add(evidence_cmd, 0)
    add(
        [
            python,
            str(scripts / "core" / "check_asset_quality.py"),
            "--results-dir",
            str(results_dir),
            "--output",
            str(quality / "asset-quality.json"),
        ],
        1,
    )
    add(
        [
            python,
            str(scripts / "core" / "check_reading_contract.py"),
            "--results-dir",
            str(results_dir),
            "--output",
            str(quality / "reading-contract.json"),
        ],
        1,
    )
    add(
        [
            python,
            str(scripts / "core" / "check_evidence_provenance.py"),
            "--results-dir",
            str(results_dir),
            "--output",
            str(quality / "evidence-provenance.json"),
        ],
        1,
    )
    # P1-2：引用漂移的把关点在 finalize_release（发布时必须显式 --allow-representative-refs），
    # 这里保持 report-consistency 只做诊断，避免让"代表锚点"的合法设计变红。
    # 0.17.0：standard/audit 还要求 vault 投影存在且通过门禁；core 不依赖 Obsidian。
    # 空资产目录只做结构冒烟时跳过 vault 检查，避免把“没有可投影资产”误判成 vault 缺失。
    if level >= 1 and assets:
        if (results_dir / "obsidian").is_dir():
            add(
                [
                    python,
                    str(scripts / "check_vault.py"),
                    "--results-dir",
                    str(results_dir),
                    "--output",
                    str(quality / "vault-check.json"),
                ],
                1,
            )
        else:
            checks.append(
                {
                    "command": f"vault-presence: {results_dir / 'obsidian'}",
                    "returncode": 1,
                    "ok": False,
                    "tail": ["standard/audit 要求 obsidian/ vault；先运行 scripts/render_vault.py。"],
                }
            )
    # 0.17.0：multi 报告也必须 report-v1；legacy 手写格式已移除，check_report_consistency 发现即失败。
    report_cmd = [
        python,
        str(scripts / "core" / "check_report_consistency.py"),
        "--results-dir",
        str(results_dir),
        "--output",
        str(quality / "report-consistency.json"),
    ]
    add(report_cmd, 1)
    # multi 是派生层：选录论点必须与单书资产逐项一致，单书改版后未同步即失败。
    add(
        [
            python,
            str(scripts / "core" / "check_multi_binding.py"),
            "--results-dir",
            str(results_dir),
            "--output",
            str(quality / "multi-binding.json"),
        ],
        1,
    )
    # R3 投影泄漏检测：audit 档执行。当前真实书若命中会暴露为审计失败，
    # 属预期信号（提示词或人工编辑把 schema 词汇写进了正文）。
    add(
        [
            python,
            str(scripts / "core" / "check_projection_leak.py"),
            "--results-dir",
            str(results_dir),
            "--output",
            str(quality / "projection-leak.json"),
        ],
        2,
    )
    add([python, str(scripts / "core" / "audit_reading.py"), "--results-dir", str(results_dir)], 1)
    add(
        [python, str(scripts / "core" / "inspect_chunks.py"), "--results-dir", str(results_dir), "--output", str(quality / "chunk-inspection.json")],
        1,
    )
    # evaluate_assets 会读 chunk-inspection.json，必须排在它后面；否则新建 results-dir 首跑必挂
    # --fast：它消费上游三份报告，把它们的当前字节纳入缓存键，上游重跑即失效。
    add(
        [python, str(scripts / "core" / "evaluate_assets.py"), "--results-dir", str(results_dir), "--output", str(quality / "evaluation-report.json")],
        1,
        extra_inputs=[
            quality / "reference-integrity.json",
            quality / "evidence-relevance.json",
            quality / "chunk-inspection.json",
        ],
    )
    packs_dir = packs_directory(skill_root, results_dir)
    pack_dirs = sorted(path for path in packs_dir.glob("*") if (path / "capabilities.json").is_file()) if packs_dir.is_dir() else []
    if pack_dirs:
        # 能力包是交付层：卡片的锚点、原文重叠与 SKILL.md 体量都要跟资产一起过门禁
        add(
            [python, str(scripts / "export" / "check_pack.py"), "--packs-dir", str(packs_dir), "--results-dir", str(results_dir), "--output", str(quality / "pack-check.json")],
            2,
        )
    if not args.skip_regression:
        add([python, str(scripts / "export" / "run_fixture_regression.py"), "--root", str(skill_root)], 2)
    add([python, str(scripts / "export" / "render_schema_doc.py"), "--check"], 1)
    add(
        [python, str(scripts / "ingest" / "check_frontmatter.py"), "--results-dir", str(results_dir), "--output", str(quality / "frontmatter-check.json")],
        2,
    )
    add(
        [
            python,
            str(scripts / "core" / "check_best_pointer.py"),
            "--results-dir",
            str(results_dir),
            "--output",
            str(quality / "best-pointer.json"),
            "--require-best",
        ],
        2,
    )
    queue = quality / "visual-review-queue.json"
    record = quality / "visual-review-record.json"
    if queue.exists() and record.exists():
        total_pages = _total_pages(results_dir)
        command = [
            python,
            str(scripts / "ingest" / "visual_coverage.py"),
            "--queue",
            str(queue),
            "--record",
            str(record),
            "--output",
            str(quality / "visual-coverage.json"),
        ]
        if total_pages:
            command.extend(["--total-pages", str(total_pages)])
        add(command, 2)
    if level >= 1:
        checks.append(structural_gate(results_dir))

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": args.profile,
        "skill_root": str(skill_root),
        "results_dir": str(results_dir),
        "checks": checks,
        "summary": {
            "total": len(checks),
            "passed": sum(1 for item in checks if item["ok"]),
            "failed": sum(1 for item in checks if not item["ok"]),
        },
    }
    out = quality / "checks-summary.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"checks={report['summary']['passed']}/{report['summary']['total']} -> {out}")
    print(f"质量报告快照 -> {quality / 'history' / ('pre-' + stamp)}")
    for item in checks:
        if not item["ok"]:
            print(f"FAILED: {item['command']}")
            for line in item["tail"]:
                print(f"  {line}")
    return 0 if report["summary"]["failed"] == 0 else 1

if __name__ == "__main__":
    raise SystemExit(main())
