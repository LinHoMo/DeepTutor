"""toolchain 统一入口：把 0.x 的独立脚本收进一个命名空间。

**为什么需要**：收编 0.x 引擎后留下了两套平行界面——``python -m funnelread``
与 67 个 ``python toolchain/xxx.py``。用户不知道该用哪套，这就是"重复"。

现在只有一套界面：``python -m funnelread tool <name> [args...]``。
旧脚本仍可单独运行（它们是内核实现，也仍被 references 文档引用），
但**不再作为对外第二套入口宣传**。

    python -m funnelread tool list            # 看全部工具与用途
    python -m funnelread tool run <name> ...  # 运行某个工具（参数原样透传）
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

TOOLCHAIN = Path(__file__).resolve().parent / "toolchain"

# 工具登记表：name -> (相对路径, 分组, 一句话用途)
# 分组只影响 list 的呈现，不影响调用。
TOOLS: Dict[str, tuple] = {
    # ---- 摄取：把 PDF/OCR 变成可读正文（需要外部二进制）----
    "extract-pdf": ("ingest/extract_pdf.py", "摄取", "PDF → 正文层（text/ocr/docling/vision 后端）"),
    "extract-pdf-resume": ("ingest/extract_pdf_resumable.py", "摄取", "整书分段续跑，中断可恢复"),
    "render-pages": ("ingest/render_pages.py", "摄取", "PDF 页渲染为 PNG（视觉复核用）"),
    "clean-ocr": ("ingest/clean_ocr_markdown.py", "摄取", "清理 OCR 产物噪声"),
    "reflow-text": ("ingest/reflow_wrapped_text.py", "摄取", "重排硬换行段落"),
    "strip-footer": ("ingest/strip_footer_noise.py", "摄取", "去除页脚页码噪声"),
    "restore-pages": ("ingest/restore_page_markers.py", "摄取", "恢复页标记"),
    "split-frontmatter": ("ingest/split_frontmatter.py", "摄取", "剥离封面/版权/目录前置层"),
    "check-frontmatter": ("ingest/check_frontmatter.py", "摄取", "校验前置层可由 raw 重建"),
    "apply-text-rules": ("ingest/apply_text_rules.py", "摄取", "按规则批量修正文"),
    "validate-headings": ("ingest/validate_headings.py", "摄取", "校验标题层级"),
    "audit-ocr": ("ingest/audit_ocr_anomalies.py", "摄取", "找出 OCR 可疑片段"),
    "compare-engines": ("ingest/compare_engines.py", "摄取", "对比多个摄取引擎的产出"),
    # ---- 视觉复核 ----
    "visual-queue": ("ingest/build_visual_queue.py", "视觉", "生成待复核页队列"),
    "visual-apply": ("ingest/apply_visual_corrections.py", "视觉", "把原页观察落成派生修正"),
    "visual-coverage": ("ingest/visual_coverage.py", "视觉", "统计视觉覆盖（已核/总页）"),
    "record-provenance": ("ingest/record_provenance.py", "视觉", "登记摄取链 provenance"),
    # ---- 定界与校验 ----
    "prepare-book": ("core/prepare_book.py", "定界", "纯文本/EPUB/HTML → 章段锚点"),
    "validate": ("core/validate_output.py", "校验", "按 output-schema.json 校验资产"),
    "verify-refs": ("core/verify_refs.py", "校验", "引用存在性核对"),
    "verify-evidence": ("core/verify_evidence.py", "校验", "证据相关性 + 数字核对"),
    "check-quality": ("core/check_asset_quality.py", "校验", "资产质量门禁"),
    "check-contract": ("core/check_reading_contract.py", "校验", "阅读契约与章节处置"),
    "check-report": ("core/check_report_consistency.py", "校验", "report-v1 与 JSON 对账"),
    "check-best": ("core/check_best_pointer.py", "校验", "最佳版本指针与发布快照"),
    "check-evidence-src": ("core/check_evidence_provenance.py", "校验", "证据等级阶梯（防自证）"),
    "check-multi": ("core/check_multi_binding.py", "校验", "多书派生绑定"),
    "check-leak": ("core/check_projection_leak.py", "校验", "投影泄漏检测（人读字段不含内部字段名）"),
    "audit-reading": ("core/audit_reading.py", "校验", "阅读覆盖审计"),
    "inspect-chunks": ("core/inspect_chunks.py", "校验", "分块体检"),
    "evaluate-assets": ("core/evaluate_assets.py", "校验", "资产指标评测"),
    "compare-assets": ("core/compare_assets.py", "校验", "新旧版本指标比较"),
    "compare-chunks": ("core/compare_chunk_profiles.py", "校验", "不同切法的可比指标"),
    # ---- 投影 ----
    "report": ("render_report.py", "投影", "single/multi JSON → report-v1 Markdown"),
    "vault": ("render_vault.py", "投影", "资产 → Obsidian vault"),
    "check-vault": ("check_vault.py", "投影", "vault 门禁（哈希/断链/块锚点）"),
    "pack": ("export/build_pack.py", "投影", "capabilities.json → 能力包"),
    "check-pack": ("export/check_pack.py", "投影", "能力包与资产绑定"),
    "route-pack": ("export/route_pack.py", "投影", "能力包路由与评测"),
    "schema-doc": ("export/render_schema_doc.py", "投影", "由 schema JSON 生成文档段"),
    "status-doc": ("export/render_status_doc.py", "投影", "生成 README 状态块"),
    # ---- 治理 ----
    "checks": ("export/run_checks.py", "治理", "三档门禁套件（core/standard/audit）"),
    "pipeline": ("export/pipeline.py", "治理", "摄取阶段 DAG（可续跑）"),
    "finalize": ("export/finalize_release.py", "治理", "发布事务：快照+best 指针"),
    "revise": ("export/revise_asset.py", "治理", "补丁式修订资产"),
    "migrate-asset": ("export/migrate_asset.py", "治理", "1.0→1.1→1.2 迁移"),
    "upgrade-1-3": ("export/upgrade_asset_1_3.py", "治理", "1.2→1.3 迁移"),
    "enrich-refs": ("core/enrich_evidence_refs.py", "治理", "为证据补多段锚点"),
    "enrich-section": ("core/enrich_section_path.py", "治理", "补 section_path"),
    "ask": ("export/ask.py", "治理", "段落检索（只回原文位置）"),
    "golden-make": ("export/make_golden_set.py", "治理", "生成黄金集"),
    "golden-eval": ("export/evaluate_golden.py", "治理", "评估黄金集一致率"),
    "fixture-regress": ("export/run_fixture_regression.py", "治理", "夹具回归"),
    "core-bundle": ("export/build_core_bundle.py", "治理", "打包核心包"),
}


def list_tools() -> int:
    groups: Dict[str, List[str]] = {}
    for name, (_rel, group, desc) in TOOLS.items():
        groups.setdefault(group, []).append(f"  {name:<20} {desc}")
    print("FunnelRead 工具（统一入口：python -m funnelread tool run <name> ...）\n")
    for group in ("摄取", "视觉", "定界", "校验", "投影", "治理"):
        if group in groups:
            print(f"[{group}]")
            print("\n".join(sorted(groups[group])))
            print()
    print(f"共 {len(TOOLS)} 个工具。也可以直接运行实现脚本（它们是同一份代码）。")
    return 0


def resolve(name: str) -> Path:
    entry = TOOLS.get(name)
    if entry is None:
        raise SystemExit(f"未知工具: {name}（用 `python -m funnelread tool list` 查看）")
    path = TOOLCHAIN / entry[0]
    if not path.is_file():
        raise SystemExit(f"工具实现缺失: {path}")
    return path


def run_tool(name: str, argv: Optional[List[str]] = None) -> int:
    """以子进程运行工具，参数原样透传（保持各脚本既有 CLI 契约）。"""
    import os

    path = resolve(name)
    proc = subprocess.run(
        [sys.executable, str(path), *(argv or [])],
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode
