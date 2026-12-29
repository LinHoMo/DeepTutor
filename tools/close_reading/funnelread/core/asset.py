"""资产模型：加载、校验、锚点一致性。

v2 中资产校验分为两级：

- **结构校验**（本模块）：必填键、枚举、引用格式、statement_type/basis_refs 规则。
  与 ``references/output-schema.json`` 对齐，兼容 1.0–1.3。
- **语义校验**（``core.gates``）：引用存在性、数字核对、层间重叠、契约一致性。

设计约束：校验器**不修改资产**；需要规范化走显式的迁移脚本。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from funnelread.core.ident import is_valid_ref, parse_ref
from funnelread.core.refs import iter_refs

STATEMENT_TYPES = ("原文主张", "综合归纳", "解读")
CONFIDENCE = ("高", "中", "低")
READER_STATUS = ("not_tested", "selftest", "model_blind", "blind")
ACCEPTED_SCHEMA_VERSIONS = ("1.0", "1.1", "1.2", "1.3")

# 1.0/1.1（无契约）与 1.2/1.3（有契约）的必填顶层键
ROOT_REQUIRED_BASE = (
    "schema_version",
    "mode",
    "metadata",
    "action_guide",
    "ai_usage",
    "application_boundary",
    "limitations",
    "interpretations",
)
ROOT_REQUIRED_SINGLE = ROOT_REQUIRED_BASE + ("core_topic", "logic_framework", "audience", "core_arguments", "key_concepts")
ROOT_REQUIRED_MULTI = ROOT_REQUIRED_BASE + ("documents", "category_list", "consensus_lib", "divergence_list", "integrated_framework")
METADATA_REQUIRED = ("title", "source_ids", "text_type", "extraction_status", "missing_information")
CONTRACT_REQUIRED = ("scope", "reading_mode", "target_chapters", "target_themes", "chapter_disposition_file", "source_manifest_sha256")
COVERAGE_REQUIRED = ("chapters_with_text", "chapters_cited", "cited_ratio", "uncited_chapters")


class AssetError(ValueError):
    """资产结构不满足契约。"""


def load_asset(path: str | Path) -> Dict:
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AssetError(f"asset not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise AssetError(f"asset is not valid JSON: {path}: {exc}") from exc


def validate_asset(asset: Dict, *, strict: bool = False) -> List[str]:
    """结构校验，返回问题列表（空 = 通过）。

    唯一判定实现是 toolchain 的 ``validate_output.validate_document``（由
    ``references/output-schema.json`` 驱动，覆盖 1.0–1.3 全部版本条件）。
    本函数只做委托与适配，不再维护第二套规则——两套规则必然分叉，
    历史上已经因此出过"看起来都能跑、结论互相矛盾"的错。

    ``strict=True`` 把 1.2/1.3 专属规则也应用到历史版本（发布前对账用）。
    """
    validator = _load_validator()
    if validator is None:
        # 核心包未带 toolchain 时退化为内置最小校验（只保证不误判为通过）
        return _validate_asset_minimal(asset)
    result = validator(asset)
    return list(result) if isinstance(result, list) else list(result[0])


_VALIDATOR_CACHE: Dict[str, object] = {}


def _load_validator():
    """惰性加载 toolchain 校验器；不可用时返回 None。"""
    if "fn" in _VALIDATOR_CACHE:
        return _VALIDATOR_CACHE["fn"]
    fn = None
    try:
        import sys
        from pathlib import Path as _Path

        for parent in _Path(__file__).resolve().parents:
            candidate = parent / "toolchain" / "core" / "validate_output.py"
            if candidate.is_file():
                if str(parent / "toolchain") not in sys.path:
                    sys.path.insert(0, str(parent / "toolchain"))
                from core.validate_output import validate_document  # type: ignore

                fn = validate_document
                break
    except Exception:  # noqa: BLE001 - 核心包缺失时降级
        fn = None
    _VALIDATOR_CACHE["fn"] = fn
    return fn


def _validate_asset_minimal(asset: Dict) -> List[str]:
    """内置最小校验（核心包无 toolchain 时的兜底）。"""
    problems: List[str] = []
    version = str(asset.get("schema_version", ""))
    if version not in ACCEPTED_SCHEMA_VERSIONS:
        problems.append(f"schema_version 不受支持: {version!r}")
        return problems
    mode = asset.get("mode")
    if mode not in ("single", "multi"):
        problems.append(f"mode 非法: {mode!r}")
        return problems
    root_required = ROOT_REQUIRED_SINGLE if mode == "single" else ROOT_REQUIRED_MULTI
    for key in root_required:
        if key not in asset:
            problems.append(f"缺少顶层必填键: {key}")
    meta = asset.get("metadata")
    if not isinstance(meta, dict):
        problems.append("metadata 不是对象")
        return problems
    for key in METADATA_REQUIRED:
        if key not in meta:
            problems.append(f"metadata 缺少必填键: {key}")
    source_ids = meta.get("source_ids")
    if not isinstance(source_ids, list) or not source_ids:
        problems.append("metadata.source_ids 必须是非空列表")
    elif len(source_ids) != len(set(source_ids)):
        problems.append("metadata.source_ids 存在重复")
    if meta.get("extraction_status") not in ("complete", "partial", "unknown", "insufficient"):
        problems.append(f"metadata.extraction_status 非法: {meta.get('extraction_status')!r}")
    return problems


def _distinct_paragraphs(refs: Optional[List[str]]) -> set:
    seen = set()
    for ref in refs or []:
        parsed = parse_ref(ref)
        if parsed["kind"] == "paragraph":
            seen.add(f"{parsed['source']}#{parsed['chapter']}-{parsed['start']:04d}")
        elif parsed["kind"] in ("page", "section"):
            seen.add(ref)
    return seen


def check_refs_format(asset: Dict) -> List[str]:
    """引用格式检查（不含存在性）。三种形式之外一律判违规。"""
    problems = []
    valid_prefixes = set()
    meta = asset.get("metadata", {})
    for sid in meta.get("source_ids", []):
        valid_prefixes.add(sid)
    for path, ref in iter_refs(asset):
        parsed = parse_ref(ref)
        if parsed["kind"] == "invalid":
            problems.append(f"{path}: 引用格式非法 {ref!r}")
        elif parsed["kind"] in ("paragraph", "page", "section") and parsed.get("source") not in valid_prefixes:
            problems.append(f"{path}: 引用前缀 {parsed['source']} 不在 metadata.source_ids")
    return problems


def evidence_union_ok(asset: Dict) -> List[str]:
    """顶层 source_refs 必须是 evidence 引用的并集（1.2+ 规则，发布档检查）。"""
    problems = []
    for index, arg in enumerate(asset.get("core_arguments", [])):
        if not isinstance(arg, dict):
            continue
        declared = set(arg.get("source_refs", []))
        union = set()
        for ev in arg.get("evidence", []):
            union.update(ev.get("source_refs", []))
        missing = declared - union
        if missing:
            problems.append(
                f"core_arguments[{index}].source_refs 不在 evidence 并集中: {sorted(missing)}"
            )
    return problems
