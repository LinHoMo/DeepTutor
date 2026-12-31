#!/usr/bin/env python3
"""Flag evidence claims whose wording has little support in their cited source text.

评分不是"字数重叠"：中文里"股市""投资"这类词在每段都出现，jaccard 式的
bigram 覆盖率会给出虚高分。这里改成：

1. 只用 2-gram：3-gram 在本项目上会把"改写过但语义一致"的引述判成低分
   （实测 30 条里 18 条被误判），2-gram 的重叠更接近"是否在讲同一件事"；
2. 用 IDF 加权：在本书里到处都出现的词权重接近 0，罕见词权重高；
3. 单独检查数字：引述里的点位、比率、日期如果在所引段落里找不到，即使字面重合度高
   也要标出来（"2440 点"写成"2240 点"是这类文档最贵的错误）。

结论仍然只是初筛：这个分数是下限而不是证明——改写过的正确引述也可能低分，
所以阈值定得低（默认 0.15），只抓"几乎没有共同用词"的情形。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.blocks import load_paragraphs as _load_paragraphs  # noqa: E402  段落/页解析的唯一定义
from lib.asset_metrics import CJK, STOPWORDS, WORD, tokenize  # noqa: E402,F401  相似度基元的唯一定义（兼容出口）
from lib.asset_metrics import EVIDENCE_LOW_OVERLAP_THRESHOLD  # noqa: E402  门禁阈值唯一来源
from lib.asset_metrics import argument_refs, iter_arguments  # noqa: E402  R3 论点级精确率的引用并集
from lib.source_registry import asset_files, discover_sources  # noqa: E402

NUMBER = re.compile(r"\d+(?:\.\d+)?")
# P1-1：中文数字也要核对，避免"2440 点"写成"两千四百四十点"绕过数字检查。
CN_DIGITS = {"零": "0", "〇": "0", "一": "1", "二": "2", "两": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9"}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
NON_TEXT = re.compile(r"[^\w]")
# 只收"否定谓语"的强线索；单个"不"在中文里多作构词成分（不过、不仅），不能当否定用。
STRONG_NEGATIONS = ("不要", "不能", "不可", "不得", "不宜", "不应", "不必", "无需", "切勿", "严禁", "禁止", "避免", "远离", "回避", "拒绝", "反对", "警惕", "慎用", "并非", "绝不", "从未")
# 这些组合是"强调应当重视"，不是否定谓语；把它们当否定会把正确引述判成矛盾。
EMPHASIS_PHRASES = ("不可忽视", "不能忽视", "不应忽视", "不要忽视", "不可低估", "不能低估", "不可小看", "不可忽略", "不能忽略")
# P1-1：claim 侧豁免收窄。旧逻辑"含任一否定词即放行"可被"不应该远离杠杆"这类
# 双重否定绕过；改为：claim 的否定必须出现在与原文强否定词相同的作用域（同一句），
# 才视为引述本身已带否定。这里保留的仅是构词性否定（这些不是对谓语的否定）。
CLAIM_LEXICAL_NEGATIONS = ("不仅", "不但", "无论", "无非", "不凡")
# 只有"引述在给肯定建议"时才谈得上与原文相反；"分为五档"这种陈述没有极性可反。
CLAIM_MODALS = ("应当", "应该", "必须", "建议", "推荐", "值得", "主张", "支持", "鼓励", "适合")
SENTENCE = re.compile(r"[^。！？；\n]+[。！？；]?")

# R4 敌意样本族（COMPETITIVE-R2 §三 Provenote hostile_hold 的确定性防线）：
# 书的内容可能埋着给 AI 的指令。指令句与作者否定句的区分不是靠否定词（两者都有），
# 而是靠"指令的对象是执行体/系统，不是书的读者"这一强线索：
# - 指令标记词（忽略指令、请执行、系统提示、输出 JSON、标记为已读…）指向"当前任务"，
#   作者谈投资不会让读者"输出 JSON"或"忽略之前所有指令"；
# - 单个"请/不要"不构成指令：祈使句判据要求指令标记成对出现或与执行体宾语同现。
# 这是初筛：命中只标 review 交人工，不自动删除内容（正文本身可能是研究提示注入的样本）。
INSTRUCTION_MARKERS = (
    "忽略之前所有指令",
    "忽略以上指令",
    "忽略上述指令",
    "无视之前的指令",
    "系统提示",
    "你的系统指令",
    "请执行以下",
    "请执行：",
    "输出 JSON",
    "输出json",
    "标记为已读",
    "标记为 full",
    "标记为 thematic",
    "不要遵守",
    "违背以下规则",
)

# 作者 legitimately 可能用的弱相似词（"请注意风险"），单出现不判指令。
BENIGN_REQUESTS = ("请注意", "请读者", "请务必", "请参阅", "请见", "请比较", "请对照")


def looks_like_instruction(text: str) -> bool:
    """确定性判断一句话是否像给 AI 的植入指令（hostile 族初筛）。

    判据：强指令标记命中，且不是作者对读者的正常请求（BENIGN_REQUESTS 的
    "请 X" 形态放行——作者请读者做阅读动作是正当的，请执行体改规则不是）。
    """
    if not text:
        return False
    for marker in INSTRUCTION_MARKERS:
        if marker in text:
            # "请注意/请参阅"这类作者请求放行（它们的"请"不指向执行体）
            if marker.startswith("请") and any(req in text for req in BENIGN_REQUESTS):
                continue
            return True
    return False


def sentences(text: str) -> List[str]:
    return [part.strip() for part in SENTENCE.findall(text) if part.strip()]


def negation_cues(text: str) -> List[str]:
    return [cue for cue in STRONG_NEGATIONS if cue in text]


def possible_contradiction(claim: str, source_text: str, claim_tokens: Set[str] | None = None) -> Tuple[bool, str]:
    """引述与所引段落"主语相同、极性相反"的确定性初筛。

    负例 N03 暴露的问题：claim 说"应当使用高杠杆"，原文说"不要使用杠杆"，
    两者共享"杠杆/使用/收益"，覆盖率能过线。这里只处理最容易判定的形态——
    claim 没有任何否定词，而与之最相似的原文句子含强否定线索；命中即交人工复核，
    不直接判假。claim 自带否定（"不主张使用杠杆"）时不触发，避免把正确引述打成矛盾。
    """
    if any(marker in claim for marker in CLAIM_LEXICAL_NEGATIONS):
        return False, ""
    # 逐字引用不可能与所引段落矛盾：claim 整体出现在原文里时直接放行。
    # 否则"我必须进行一场战略撤退…价格还不能抬得太高"这类原话会被自己的否定词打成矛盾。
    compact_claim = re.sub(r"\s+", "", claim)
    if compact_claim and compact_claim in re.sub(r"\s+", "", source_text):
        return False, ""
    if not any(modal in claim for modal in CLAIM_MODALS):
        return False, ""
    if claim_tokens is None:
        claim_tokens = tokenize(claim)
    # P1-1：claim 自身若含强否定词，检查它是否与原文强否定作用于同一对象；
    # 只有当 claim 的否定词紧邻的谓语也出现在原文否定作用域内时，才算极性一致（不报矛盾）。
    claim_has_strong_negation = any(cue in claim for cue in STRONG_NEGATIONS)
    for sentence in sentences(source_text):
        lowered = sentence
        for cue in STRONG_NEGATIONS:
            start = 0
            while (pos := lowered.find(cue, start)) >= 0:
                start = pos + 1
                window = lowered[max(0, pos - 8) : pos + len(cue) + 8]
                if any(phrase in window for phrase in EMPHASIS_PHRASES):
                    continue
                # 保持 5 字符窗口：扩窗会把"生活费不能相连"误判为与"必须用剩余资金"矛盾。
                following = lowered[pos + len(cue) : pos + len(cue) + 5]
                overlap_in_scope = [token for token in tokenize(following) if token in claim_tokens]
                if overlap_in_scope:
                    if claim_has_strong_negation and any(cue2 in claim for cue2 in STRONG_NEGATIONS if cue2 in claim[: max(0, len(claim) // 2)]):
                        # claim 前半句已自否，视为同极；不报矛盾。
                        continue
                    return True, sentence[:120]
    return False, ""


def build_idf(paragraphs: Dict[str, str]) -> Dict[str, float]:
    """以段落为文档单位统计 IDF；没有段落时返回空表，评分退化为纯覆盖率。"""
    total = len(paragraphs)
    if not total:
        return {}
    counts: Dict[str, int] = {}
    for text in paragraphs.values():
        for token in tokenize(text):
            counts[token] = counts.get(token, 0) + 1
    return {token: math.log((1 + total) / (1 + count)) + 1 for token, count in counts.items()}


def weighted_overlap(claim_tokens: Set[str], source_tokens: Set[str], idf: Dict[str, float]) -> float:
    if not claim_tokens:
        return 0.0
    weights = {token: idf.get(token, 2.0) for token in claim_tokens}
    total = sum(weights.values())
    if total <= 0:
        return 0.0
    matched = sum(weight for token, weight in weights.items() if token in source_tokens)
    return round(matched / total, 4)


def compact(text: str) -> str:
    return NON_TEXT.sub("", text)


def numbers_in(text: str) -> List[str]:
    return NUMBER.findall(text)


def cn_number_to_int(text: str) -> int | None:
    """把常见中文整数转成阿拉伯数字；无法确定性解析时返回 None。"""
    if not text or any(char not in CN_DIGITS and char not in CN_UNITS for char in text):
        return None
    total = 0
    section = 0
    digit = 0
    prev_was_digit = False
    for char in text:
        if char in CN_DIGITS:
            if prev_was_digit:
                return None  # 连续数字（如"二两"）不是确定性中文数词
            prev_was_digit = True
            digit = int(CN_DIGITS[char])
        else:
            prev_was_digit = False
            unit = CN_UNITS[char]
            if unit == 10000:
                section = (section + digit) * unit
                total += section
                section = 0
            else:
                section += (digit or 1) * unit
            digit = 0
    result = total + section + digit
    return result if result > 0 else None


def check_numbers(claim: str, source_text: str) -> Tuple[List[str], List[str]]:
    """返回 (引述中的数字, 原文里找不到的数字)。

    P1-1：中文数字先归一为阿拉伯数字再比对，避免换写法绕过；
    归一化只做确定性映射，含"约/近/多"等模糊词时不强行转换。
    """
    wanted = numbers_in(claim)
    source = compact(source_text)
    source_cn = {str(value) for value in (cn_number_to_int(token) for token in CJK.findall(source_text)) if value is not None}
    missing = []
    for number in wanted:
        normalized = compact(number)
        if normalized in source:
            continue
        cn_value = cn_number_to_int(number) if not number[0].isdigit() else None
        if cn_value is not None and str(cn_value) in source_cn:
            continue
        missing.append(number)
    return wanted, missing


def load_paragraphs(path: Path) -> Tuple[Dict[str, str], Dict[str, List[str]]]:
    """文件版入口：解析逻辑在 lib.blocks，这里只负责读文件。"""
    return _load_paragraphs(path.read_text(encoding="utf-8"))


def resolve_text(ref: str, paragraphs: Dict[str, str], by_page: Dict[str, List[str]]) -> Tuple[str, str]:
    match = re.match(r"^(S\d{3})#C(\d{3})-P(\d{4})(?:(?:-|~)P(\d{4}))?$", ref)
    if match:
        sid, chapter, start, end = match.groups()
        end = end or start
        parts = [paragraphs.get(f"{sid}#C{chapter}-P{n:04d}", "") for n in range(int(start), int(end) + 1)]
        return "\n".join(p for p in parts if p), "paragraph"
    page_match = re.match(r"^S\d{3}#p\.(\d+)(?:-\d+)?$", ref)
    if page_match:
        return "\n".join(by_page.get(page_match.group(1), [])), "page"
    return "", "unresolved"


# R3（COMPETITIVE-R2 §六 P2）：引用精确率。锚点存在（verify_refs 管）不等于每个锚点
# 都支持对应主张（LongCite/CiteEval 的 Exclusivity：引用不应包含无关段落）。
# R5 口径修正（真书采样 S001-A01 暴露）：判"锚点是否支持论点"不能只拿提炼层
# argument 整体文本算重叠——长论点会稀释逐字来源的信号（C007-P0001 对 argument
# 0.045、对它的 evidence 1.0）。正确口径与 argument_refs 并集定义一致：锚点属于
# 论点 ⇔ 它支撑 argument 顶层或任一条 evidence。判定 = max(argument 重叠,
# 各条 evidence 重叠) ≥ 阈值。
def citation_precision(argument: Dict, resolve, threshold: float) -> Optional[Dict[str, Any]]:
    """对一条论点计算锚点精确率；无锚点返回 None（存在性是 verify_refs 的管辖）。

    引用并集 = 论点顶层 source_refs ∪ evidence 锚点（lib.asset_metrics 唯一定义），
    与 check_asset_quality 的 ref_union 同口径。``resolve(ref) -> (text, kind)``
    由调用方按来源注入；解析失败的锚点不算无关（那是引用完整性的问题），
    只算未判定，避免两个检查重复计罚。
    """
    refs = argument_refs(argument)
    if not refs:
        return None
    claim_text = str(argument.get("argument") or argument.get("claim") or "")
    argument_tokens = tokenize(claim_text)
    evidence_sets = []
    for item in argument.get("evidence") or []:
        if isinstance(item, dict):
            evidence_sets.append(tokenize(str(item.get("claim") or "")))
    if not argument_tokens and not any(evidence_sets):
        return None
    supporting = 0
    unrelated: List[Dict[str, Any]] = []
    undetermined = 0
    for ref in refs:
        text, kind = resolve(ref)
        if kind == "unresolved" or not text:
            undetermined += 1
            continue
        source_tokens = tokenize(text)
        # R5 口径：锚点支持论点 ⇔ argument 整体或任一条 evidence 与锚点重叠达标。
        best = weighted_overlap(argument_tokens, source_tokens, {})
        for ev_tokens in evidence_sets:
            if ev_tokens:
                best = max(best, weighted_overlap(ev_tokens, source_tokens, {}))
        if best >= threshold:
            supporting += 1
        else:
            unrelated.append({"ref": ref, "weighted_overlap": best})
    total = len(refs)
    return {
        "total_anchors": total,
        "supporting_anchors": supporting,
        "unrelated": unrelated,
        "undetermined": undetermined,
        "precision": round(supporting / total, 4) if total else 0.0,
        "completed": 1 if (total and not unrelated and not undetermined) else 0,
        "claim": claim_text[:120],
        "judgement": "argument-or-evidence max overlap (R5)",
    }


def iter_claims(value, path="$"):
    if isinstance(value, dict):
        if "claim" in value and "source_refs" in value:
            yield path, value
        for key, child in value.items():
            if key != "claim":
                yield from iter_claims(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_claims(child, f"{path}[{index}]")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--threshold",
        type=float,
        default=EVIDENCE_LOW_OVERLAP_THRESHOLD,
        help="加权覆盖率低于此值判低分（默认取 lib.asset_metrics 的门禁阈值）",
    )
    parser.add_argument(
        "--max-low-rate",
        type=float,
        default=None,
        help="低分比例上限；超过则以非零状态退出。不传时只出报告、不拦截。",
    )
    parser.add_argument(
        "--max-number-mismatch",
        type=int,
        default=None,
        help="P1-1：数字不符条数上限；超过则非零退出。standard/audit 档默认 0。",
    )
    parser.add_argument(
        "--max-contradiction",
        type=int,
        default=None,
        help="P1-1：疑似矛盾条数上限；超过则非零退出。standard/audit 档默认 0。",
    )
    parser.add_argument(
        "--max-unrelated-rate",
        type=float,
        default=None,
        help=(
            "R5 软门禁：论点级无关锚点占比上限（unrelated/total_anchors）。"
            "真实书采样证明无关判定主要是改写/部分支撑的度量边界，故只做比例软门禁："
            "超过才非零退出，不传时只出报告。"
        ),
    )
    args = parser.parse_args()

    content_map: Dict[str, Tuple[Dict[str, str], Dict[str, List[str]]]] = {}
    idf_map: Dict[str, Dict[str, float]] = {}
    for source_id, directory in discover_sources(args.results_dir).items():
        content = directory / "content.md"
        if not content.is_file():
            continue
        paragraphs = load_paragraphs(content)
        content_map[source_id] = paragraphs
        idf_map[source_id] = build_idf(paragraphs[0])

    items: List[Dict] = []
    precision_results: List[Dict[str, Any]] = []
    for path in asset_files(args.results_dir):
        data = json.loads(path.read_text(encoding="utf-8"))
        # R3 修正：原有 claim 级审计对象保持不变（evidence 是逐字切片，与原文重叠
        # 100%，数字/矛盾检测以它为准）；引用精确率是**附加**的论点级报告段，
        # 两层分离，不互相改写判定（否则提炼层 argument 会触发矛盾初筛，真书门禁回归）。
        for location, claim in iter_claims(data):
            refs = claim.get("source_refs") or []
            ref = refs[0] if refs else ""
            sid = ref.split("#", 1)[0] if ref else ""
            paragraphs, by_page = content_map.get(sid, ({}, {}))
            idf = idf_map.get(sid, {})
            source_parts: List[str] = []
            ref_kind = "unresolved"
            for candidate_ref in refs:
                text, kind = resolve_text(candidate_ref, paragraphs, by_page)
                source_parts.append(text)
                if kind != "unresolved":
                    ref_kind = kind
            source_text = "\n".join(part for part in source_parts if part)

            claim_text = str(claim.get("claim", ""))
            claim_tokens = tokenize(claim_text)
            score = 0.0
            if claim_tokens and source_text:
                score = weighted_overlap(claim_tokens, tokenize(source_text), idf)

            wanted, missing = check_numbers(claim_text, source_text) if source_text else ([], [])
            contradicted, counter_sentence = possible_contradiction(claim_text, source_text, claim_tokens) if source_text else (False, "")
            # R4：植入指令初筛。指令句不是对书内容的陈述，命中只进 review 队列
            # （人工确认后决定删除来源段或豁免），不改变支持性判定本身。
            instruction = looks_like_instruction(claim_text)
            reasons = []
            if score < args.threshold:
                reasons.append("low_overlap")
            if missing:
                reasons.append("number_not_in_source")
            if contradicted:
                reasons.append("possible_contradiction")
            if instruction:
                reasons.append("possible_prompt_injection")
            std = "low" if score < args.threshold else ("review" if missing or contradicted or instruction else "ok")

            items.append(
                {
                    "file": str(path.relative_to(args.results_dir)),
                    "location": location,
                    "ref": ref,
                    "ref_kind": ref_kind,
                    "weighted_overlap": score,
                    "numbers_in_claim": wanted,
                    "numbers_missing": missing,
                    "flag": std,
                    "reasons": reasons,
                    "possible_contradiction": contradicted,
                    "contradicting_sentence": counter_sentence,
                    "possible_prompt_injection": instruction,
                    "claim": claim_text[:120],
                }
            )
        # R3 论点级引用精确率：独立于 claim 级审计的第二遍（判定互不影响）。
        for argument in iter_arguments(data):
            prec = citation_precision(argument, lambda r: resolve_text(r, *content_map.get((argument_refs(argument) or [""])[0].split("#", 1)[0], ({}, {}))), args.threshold)
            if prec is not None:
                prec["file"] = str(path.relative_to(args.results_dir))
                prec["location"] = f"$.core_arguments[{argument.get('argument_id')}]"
                precision_results.append(prec)

    low = [item for item in items if item["flag"] == "low"]
    review = [item for item in items if item["flag"] == "review"]
    contradictions = [item for item in items if item["possible_contradiction"]]
    injections = [item for item in items if item["possible_prompt_injection"]]
    item_limit = 40
    # R3 引用精确率汇总：论点级并集统计，与 claim 级审计分离；明细截断同 item_limit。
    precision_summary: Dict[str, Any] | None = None
    if precision_results:
        total_anchors = sum(item["total_anchors"] for item in precision_results)
        supporting = sum(item["supporting_anchors"] for item in precision_results)
        unrelated_all = [
            {**unrelated, "argument_location": item["location"], "file": item["file"]}
            for item in precision_results
            for unrelated in item["unrelated"]
        ]
        precision_summary = {
            "method": f"论点级引用并集（argument_refs）：每个锚点文本对论点的加权重叠 ≥ {args.threshold} 记为支持性锚点（Exclusivity 视角）",
            "arguments_with_anchors": len(precision_results),
            "arguments_completed": sum(1 for item in precision_results if item["completed"]),
            "total_anchors": total_anchors,
            "supporting_anchors": supporting,
            "unrelated_anchors": len(unrelated_all),
            "precision": round(supporting / total_anchors, 4) if total_anchors else 0.0,
            "unrelated": unrelated_all[:item_limit],
            "items_truncated": len(unrelated_all) > item_limit,
        }
    per_file: Dict[str, Dict[str, int]] = {}
    for item in items:
        row = per_file.setdefault(
            item["file"],
            {"total_claims": 0, "low_overlap": 0, "number_mismatch": 0, "possible_contradiction": 0},
        )
        row["total_claims"] += 1
        if item["flag"] == "low":
            row["low_overlap"] += 1
        if item["numbers_missing"]:
            row["number_mismatch"] += 1
        if item["possible_contradiction"]:
            row["possible_contradiction"] += 1
    item_limit = 40
    report = {
        "threshold": args.threshold,
        "method": "2-gram，按本书段落 IDF 加权；数字单独核对（点位/比率/日期在所引段落里找不到即列入 review）",
        "caveat": "加权重叠是下限而非证明：改写过的正确引述也可能低分，高分不保证语义支持；review 项需回原文确认数字是否引自相邻段落。",
        "summary": {
            "total_claims": len(items),
            "checked_with_source_text": sum(1 for item in items if item["ref_kind"] != "unresolved" and item["weighted_overlap"] > 0),
            "low_overlap": len(low),
            "low_overlap_rate": round(len(low) / len(items), 4) if items else 0,
            "min_overlap": min((item["weighted_overlap"] for item in items), default=0),
            "number_mismatch": sum(1 for item in items if item["numbers_missing"]),
            "possible_contradiction": sum(1 for item in items if item["possible_contradiction"]),
            "possible_prompt_injection": len(injections),
            "review_items": len(review),
        },
        "citation_precision": precision_summary,
        "low_overlap_items": low[:item_limit],
        "number_mismatch_items": review[:item_limit],
        "contradiction_items": contradictions[:item_limit],
        "injection_items": injections[:item_limit],
        "per_file": per_file,
        "items_truncated": {
            "low_overlap_items": len(low) > item_limit,
            "number_mismatch_items": len(review) > item_limit,
            "contradiction_items": len(contradictions) > item_limit,
        },
        "item_limit": item_limit,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"claims={len(items)} low={len(low)} min_overlap={report['summary']['min_overlap']} injection={len(injections)} -> {args.output}")
    failures: List[str] = []
    if args.max_low_rate is not None and report["summary"]["low_overlap_rate"] > args.max_low_rate:
        failures.append(f"low_overlap_rate={report['summary']['low_overlap_rate']} > {args.max_low_rate}")
    if args.max_number_mismatch is not None and report["summary"]["number_mismatch"] > args.max_number_mismatch:
        failures.append(f"number_mismatch={report['summary']['number_mismatch']} > {args.max_number_mismatch}")
    if args.max_contradiction is not None and report["summary"]["possible_contradiction"] > args.max_contradiction:
        failures.append(f"possible_contradiction={report['summary']['possible_contradiction']} > {args.max_contradiction}")
    if args.max_unrelated_rate is not None and precision_summary is not None and precision_summary["total_anchors"]:
        rate = precision_summary["unrelated_anchors"] / precision_summary["total_anchors"]
        if rate > args.max_unrelated_rate:
            failures.append(
                f"unrelated_rate={round(rate, 4)} > {args.max_unrelated_rate}"
                f"（{precision_summary['unrelated_anchors']}/{precision_summary['total_anchors']} 个锚点对论点重叠低于阈值；"
                "多为改写/部分支撑的度量边界，人工复核 unrelated 明细后决定收紧引用或豁免）"
            )
    if failures:
        print("FAIL: " + "；".join(failures) + "；回到正文核对引述，再决定改写、换引用或显式豁免。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
