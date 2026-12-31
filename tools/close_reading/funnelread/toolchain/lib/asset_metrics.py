"""FunnelRead 资产的可复算指标。

0.10.x 的质量报告分散在多个脚本里：论点数量在 evaluate_assets、章节覆盖在
audit_reading、引用并集在 verify_refs，彼此对不上。这里把"一个资产到底有多少
论点、引用了多少章节、置信度分布如何、论点是否重复"收敛成一份可复算的指标，
新增门禁、择优与修订报告都只读这一份，避免再出现"两个脚本各说各话"。
"""

from __future__ import annotations

import hashlib
import sys
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from lib.source_registry import asset_files, discover_sources  # noqa: F401  asset_files 为兼容出口

from funnelread.core.ident import PARA_REF  # noqa: E402  唯一实现在 core.ident
CHAPTER_REF = re.compile(r"^S\d{3}#(C\d{3})(?:-|$)")

# 证据门禁的低分阈值（唯一来源）：verify_evidence 用它判 low_overlap，
# 任何"补引用"的辅助脚本都不得低于它，否则可以用低阈值把低分证据刷过门禁。
EVIDENCE_LOW_OVERLAP_THRESHOLD = 0.15

# --- 文本相似度基元（tokenize）-------------------------------------------------
# 原先定义在 core/verify_evidence.py，lib 反向 import core 形成循环依赖。
# 现在下沉到 lib：证据检查与去重指标共用同一份 2-gram 定义。
CJK = re.compile(r"[\u4e00-\u9fff]+")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]+")
STOPWORDS = {"的", "了", "和", "是", "在", "对", "为", "有", "被", "把", "这", "那", "与", "及", "也", "就", "而", "其", "中", "上", "下", "不", "一", "一个"}


def tokenize(text: str, ngrams: Tuple[int, ...] = (2,)) -> Set[str]:
    """中文按 n-gram、英文按词切分；停用词不计。证据重叠与论点去重的唯一实现。"""
    tokens: Set[str] = set()
    for run in CJK.findall(text):
        for size in ngrams:
            for index in range(len(run) - size + 1):
                gram = run[index : index + size]
                if gram not in STOPWORDS:
                    tokens.add(f"{size}:{gram}")
        if len(run) == 1 and run not in STOPWORDS:
            tokens.add(run)
    for word in WORD.findall(text.lower()):
        tokens.add(f"w:{word}")
    return tokens


# --- 哈希基元 ----------------------------------------------------------------
# 资产/来源哈希的唯一实现：大写十六进制，流式读取，避免 8 份各写一遍。
def sha256_file(path: Path) -> str:
    """唯一实现在 funnelread.core.store（大写、流式）；此处仅为兼容出口。"""
    from funnelread.core.store import sha256_file as _impl
    return _impl(path)


def sha256_bytes(data: bytes) -> str:
    from funnelread.core.store import sha256_bytes as _impl
    return _impl(data)


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


# --- 资产写盘：备份 + 原子替换 -------------------------------------------------
def atomic_write_text(path: Path, text: str) -> None:
    """先写同目录临时文件再 os.replace：中途失败不会留下半截产物。"""
    path = Path(path)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def backup_file(path: Path) -> Path:
    """写前备份：首选 <file>.bak；已存在则追加 UTC 时间戳，绝不覆盖旧备份。"""
    path = Path(path)
    candidate = path.with_name(path.name + ".bak")
    if candidate.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        candidate = path.with_name(f"{path.name}.bak.{stamp}")
    shutil.copy2(path, candidate)
    return candidate


def write_json_with_backup(path: Path, data: Any) -> Path:
    """备份原文件后原子写入 JSON；返回备份路径。"""
    backup = backup_file(path)
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return backup


def iter_documents(asset: Dict[str, Any]):
    """单书资产产出自身；多书资产逐文档产出，供指标统一计算。"""
    if asset.get("mode") == "multi":
        for document in asset.get("documents", []):
            yield document
    else:
        yield asset


def iter_arguments(asset: Dict[str, Any]):
    for document in iter_documents(asset):
        for argument in document.get("core_arguments", []):
            yield argument


def iter_themes(asset: Dict[str, Any]):
    for document in iter_documents(asset):
        for theme in document.get("theme_tree", []):
            yield theme


def argument_refs(argument: Dict[str, Any], include_evidence: bool = True) -> List[str]:
    refs: List[str] = []
    for ref in argument.get("source_refs") or []:
        if isinstance(ref, str) and ref not in refs:
            refs.append(ref)
    if include_evidence:
        for evidence in argument.get("evidence") or []:
            for ref in evidence.get("source_refs") or []:
                if isinstance(ref, str) and ref not in refs:
                    refs.append(ref)
    return refs


def evidence_refs(argument: Dict[str, Any]) -> List[str]:
    refs: List[str] = []
    for evidence in argument.get("evidence") or []:
        for ref in evidence.get("source_refs") or []:
            if isinstance(ref, str) and ref not in refs:
                refs.append(ref)
    return refs


def ref_chapter(ref: str) -> Optional[str]:
    match = PARA_REF.match(ref)
    if match:
        return "C" + match.group(2)
    match = CHAPTER_REF.match(ref)
    if match:
        return match.group(1)
    return None


def ref_chapter_key(ref: str) -> Optional[str]:
    """带来源前缀的章节键：multi 的 C013 不能与另一本书的 C013 合并。"""
    chapter = ref_chapter(ref)
    source = ref.split("#", 1)[0] if "#" in ref else ""
    return f"{source}#{chapter}" if chapter and source else None


def refs_chapters(refs: Iterable[str]) -> Set[str]:
    chapters: Set[str] = set()
    for ref in refs:
        chapter = ref_chapter(ref)
        if chapter:
            chapters.add(chapter)
    return chapters


def load_chapter_texts(parents_path: Path) -> Dict[str, str]:
    """读取 parents.jsonl 的 chapter_id -> 文本。

    只把真正有正文的章节算作"可被语义覆盖"的章节；空白章节记录在
    `empty_chapters`，不能拿来把覆盖率做高。
    """
    chapters: Dict[str, str] = {}
    if not parents_path.is_file():
        return chapters
    for line in parents_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        chapter = row.get("chapter_id")
        text = row.get("text") or ""
        if not chapter:
            continue
        if chapter not in chapters:
            chapters[chapter] = ""
        chapters[chapter] += "\n" + text
    return chapters


def find_extract_dir(results_dir: Path, source_id: str) -> Optional[Path]:
    """按 manifest 找提取目录；来源发现的唯一实现在 lib.source_registry。"""
    return discover_sources(results_dir).get(source_id)


def _document_coverage(document: Dict[str, Any], results_dir: Optional[Path]) -> Dict[str, Any]:
    source_ids = [str(item) for item in (document.get("metadata") or {}).get("source_ids", [])]
    source_id = str(document.get("source_id") or (source_ids[0] if source_ids else ""))
    refs = [ref for argument in document.get("core_arguments", []) for ref in argument_refs(argument)]
    cited = refs_chapters(refs)
    chapter_texts: Dict[str, str] = {}
    extract_dir = find_extract_dir(results_dir, source_id) if results_dir and source_id else None
    if extract_dir:
        chapter_texts = load_chapter_texts(extract_dir / "parents.jsonl")
    with_text = {chapter for chapter, text in chapter_texts.items() if text.strip()}
    empty = {chapter for chapter, text in chapter_texts.items() if not text.strip()}
    total = len(with_text)
    ratio = round(len(cited & with_text) / total, 4) if total else 0.0
    mode = str(
        document.get("scope")
        or (document.get("metadata") or {}).get("coverage_mode")
        or "thematic"
    )
    return {
        "source_id": source_id,
        "coverage_mode": mode,
        "chapters_with_text": total,
        "chapters_cited": len(cited & with_text),
        "cited_ratio": ratio,
        "uncited_chapters": sorted(with_text - cited),
        "empty_chapters": sorted(empty),
        "extract_dir": str(extract_dir) if extract_dir else None,
        "note": "reading_coverage 只审计父块是否被加载；citation_coverage 只审计论点引用章节；阅读契约见 metadata.reading_contract。",
    }


def semantic_coverage(asset: Dict[str, Any], results_dir: Optional[Path]) -> Dict[str, Any]:
    documents = list(iter_documents(asset))
    per_document = [_document_coverage(document, results_dir) for document in documents]
    if len(per_document) == 1:
        return per_document[0]
    total = sum(item["chapters_with_text"] for item in per_document)
    cited = sum(item["chapters_cited"] for item in per_document)
    return {
        "coverage_mode": "multi",
        "chapters_with_text": total,
        "chapters_cited": cited,
        "cited_ratio": round(cited / total, 4) if total else 0.0,
        "documents": per_document,
        "note": "多书资产按文档分别计算；总覆盖率只用于汇总，不替代单书判断。",
    }



def confidence_counts(asset: Dict[str, Any]) -> Dict[str, int]:
    counts = {"高": 0, "中": 0, "低": 0}
    for argument in iter_arguments(asset):
        value = argument.get("confidence")
        if value in counts:
            counts[value] += 1
    return counts


def argument_similarity(left: str, right: str) -> float:
    # 复用本模块的 2-gram 定义（与证据检查同源），避免"去重一套、证据一套"。
    left_tokens = tokenize(left)
    right_tokens = tokenize(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return round(len(left_tokens & right_tokens) / len(left_tokens | right_tokens), 4)


def similarity_pairs(asset: Dict[str, Any]) -> List[Dict[str, Any]]:
    arguments = list(iter_arguments(asset))
    pairs: List[Dict[str, Any]] = []
    for index, left in enumerate(arguments):
        for right in arguments[index + 1 :]:
            pairs.append(
                {
                    "left": left.get("argument_id") or left.get("argument", "")[:20],
                    "right": right.get("argument_id") or right.get("argument", "")[:20],
                    "similarity": argument_similarity(str(left.get("argument", "")), str(right.get("argument", ""))),
                }
            )
    return sorted(pairs, key=lambda item: item["similarity"], reverse=True)


def theme_index(asset: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    mapping: Dict[str, Dict[str, Any]] = {}
    for theme in iter_themes(asset):
        for argument_id in theme.get("argument_ids") or []:
            mapping[str(argument_id)] = theme
    return mapping


def theme_stats(asset: Dict[str, Any]) -> Dict[str, Any]:
    themes = list(iter_themes(asset))
    mapping = theme_index(asset)
    sizes = {str(theme.get("theme", "")): len(theme.get("argument_ids") or []) for theme in themes}
    singleton = sorted(name for name, size in sizes.items() if size < 2)
    oversized = sorted(name for name, size in sizes.items() if size > 5)
    return {
        "theme_count": len(themes),
        "theme_argument_counts": sizes,
        "singleton_themes": singleton,
        "oversized_themes": oversized,
        "argument_to_theme": {arg: str(theme.get("theme", "")) for arg, theme in mapping.items()},
    }


def build_metrics(asset: Dict[str, Any], results_dir: Optional[Path] = None) -> Dict[str, Any]:
    arguments = list(iter_arguments(asset))
    document = next(iter(iter_documents(asset)), asset)
    budget_exception = (document.get("metadata") or {}).get("argument_budget_exception") or {}
    approved_limit = 16
    if isinstance(budget_exception, dict) and budget_exception.get("reason"):
        try:
            approved_limit = max(16, int(budget_exception.get("approved_limit", 20)))
        except (TypeError, ValueError):
            approved_limit = 20
    if not isinstance(budget_exception, dict):
        budget_exception = {}
    top_refs: List[str] = []
    union_refs: List[str] = []
    evidence_union: List[str] = []
    for argument in arguments:
        for ref in argument.get("source_refs") or []:
            if isinstance(ref, str) and ref not in top_refs:
                top_refs.append(ref)
        for ref in evidence_refs(argument):
            if ref not in evidence_union:
                evidence_union.append(ref)
        for ref in argument_refs(argument):
            if ref not in union_refs:
                union_refs.append(ref)

    chapters = {key for ref in union_refs if (key := ref_chapter_key(ref))}
    themes = theme_stats(asset)
    pairs = similarity_pairs(asset)
    confidence = confidence_counts(asset)
    statement_counts = {"原文主张": 0, "综合归纳": 0, "解读": 0}
    for argument in arguments:
        statement_type = argument.get("statement_type")
        if statement_type in statement_counts:
            statement_counts[statement_type] += 1
    depths = [len(argument.get("section_path") or []) for argument in arguments]
    counts = {
        "arguments": len(arguments),
        "themes": themes["theme_count"],
        "top_level_refs": len(top_refs),
        "evidence_union_refs": len(evidence_union),
        "union_refs": len(union_refs),
        "chapters_cited": len(chapters),
        "high_confidence": confidence["高"],
        "medium_confidence": confidence["中"],
        "low_confidence": confidence["低"],
        "statement_types": statement_counts,
        "non_original_arguments": statement_counts["综合归纳"] + statement_counts["解读"],
        "counter_evidence": sum(1 for argument in arguments if argument.get("counter_evidence")),
        "evidence_claims": sum(len(argument.get("evidence") or []) for argument in arguments),
        "actions": sum(len(document.get("action_guide") or []) for document in iter_documents(asset)),
        "concepts": sum(len(document.get("key_concepts") or []) for document in iter_documents(asset)),
        "limitations": sum(len(document.get("limitations") or []) for document in iter_documents(asset)),
        "singleton_themes": len(themes["singleton_themes"]),
        "section_path_mean_depth": round(sum(depths) / len(depths), 4) if depths else 0.0,
        "max_argument_similarity": pairs[0]["similarity"] if pairs else 0.0,
        "max_pair": pairs[0] if pairs else None,
        "refs_per_argument": round(len(union_refs) / len(arguments), 4) if arguments else 0.0,
        "argument_budget_limit": 16,
        "argument_budget_approved_limit": approved_limit,
        "argument_budget_exception": budget_exception or None,
        "argument_budget_ok": len(arguments) <= approved_limit,
    }
    metrics: Dict[str, Any] = {
        "metrics": counts,
        "themes": themes,
        "similarity_pairs": pairs[:20],
        "ref_union": {
            "top_level_refs": top_refs,
            "evidence_union_refs": evidence_union,
            "missing_from_top": [ref for ref in evidence_union if ref not in top_refs],
            "extra_top": [ref for ref in top_refs if ref not in evidence_union],
            "pass": not [ref for ref in evidence_union if ref not in top_refs],
        },
    }
    coverage = semantic_coverage(asset, results_dir)
    metrics["citation_coverage"] = coverage
    metrics["semantic_coverage"] = coverage  # 1.2 旧字段名，保留兼容
    return metrics
