"""人类阅读视图：把审计资产投影成可安心阅读的文字。

设计取舍（重要）：

- JSON 是审计真源，evidence.claim 里的页码标记、残缺引号属于提取层痕迹。
  直接改 JSON 会让 best.json / release / packs / multi 绑定全部失效，
  因此清洗只发生在投影层；审计字段在 JSON 中保持原样。
- `display` 是可选的人类覆盖层：title / summary / key_points 存在时优先使用，
  没有 key_points 时从 `argument` 确定性拆分，不新增任何主张。
- 所有函数都是纯函数，同一份 JSON 永远投影出同样的文字。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

# OCR 页码标记：[40]不要相信…（句首）、…同意[29]（句尾）、…在[1]Grammer…（词间）都要清掉。
# 只匹配纯数字方括号，不碰 [READING-BOUNDARY] / [!summary] 这类 callout 或 Markdown 链接。
_OCR_PAGE = re.compile(r"\[\d{1,3}\]")
_CJK_SPACE = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")
_SPACES = re.compile(r"\s+")
_DUP_PUNCT = re.compile(r"([，。；：、！？])\1+")
# 句末标点（可带收尾引号）：要点只在这里切分，绝不从句子中间断开。
_SENTENCE_END = re.compile(r"[。！？]+[”’」』]*")
_QUOTE_PAIRS = (("“", "”"), ("「", "」"), ("『", "』"), ("‘", "’"))


def join_values(value: Any, separator: str = "；") -> str:
    """把 list / tuple / str 统一成可读文本，避免 Python repr 泄漏到正文。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return separator.join(prose(item) for item in value if item not in (None, ""))
    return prose(value)


def balance_quotes(text: str) -> str:
    value = text.strip()
    for left, right in _QUOTE_PAIRS:
        while value.startswith((right,)):
            value = value[1:].lstrip()
        while value.endswith((left,)):
            value = value[:-1].rstrip()
        if value.count(left) > value.count(right):
            value += right * (value.count(left) - value.count(right))
        elif value.count(right) > value.count(left):
            value = left * (value.count(right) - value.count(left)) + value
    return value


def prose(value: Any) -> str:
    """清洗一段要给人看的文字，不改 JSON。"""
    text = join_values(value, "") if isinstance(value, (list, tuple, set)) else str(value or "")
    text = _SPACES.sub(" ", text).strip()
    text = _OCR_PAGE.sub(" ", text)
    text = _CJK_SPACE.sub("", text).strip()
    # ASCII 单引号在中文里成对出现时是排版噪声；只转换明确成对且两侧都是中文的情形。
    text = re.sub(r"(?<=[\u4e00-\u9fff])'([^'\n]{1,24})'(?=[\u4e00-\u9fff，。；：、！？])", r"“\1”", text)
    text = _DUP_PUNCT.sub(r"\1", text)
    text = re.sub(r"\s+([，。；：、！？])", r"\1", text)
    text = balance_quotes(text)
    return text.strip()


def short_label(value: Any, limit: int = 24) -> str:
    """生成文件名/标题用的短标签：在词或标点边界截断，绝不留下省略号。"""
    text = prose(value)
    if not text:
        return "未命名"
    if len(text) <= limit:
        return text.rstrip(" ，。；：、！？·-—")
    head = text[:limit]
    boundary = max(head.rfind(mark) for mark in "，。；：、！？ ·")
    if boundary >= max(6, limit // 3):
        head = head[:boundary]
    return head.rstrip(" ，。；：、！？·-—") or text[:limit].rstrip(" ，。；：、！？·-—")


def detail(value: Any, limit: int = 80) -> str:
    """正文摘录：允许省略号，但保证引号闭合。"""
    text = prose(value)
    if len(text) <= limit:
        return text
    return balance_quotes(text[: max(1, limit - 1)].rstrip() + "…")


def display_of(argument: Dict[str, Any]) -> Dict[str, Any]:
    display = argument.get("display")
    return display if isinstance(display, dict) else {}


def split_sentences(text: str) -> List[str]:
    """按句末标点切句；收尾引号跟着上一句，无句末标点的尾巴单独成句。"""
    sentences: List[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        piece = prose(text[start : match.end()])
        if piece:
            sentences.append(piece)
        start = match.end()
    tail = prose(text[start:])
    if tail:
        sentences.append(tail)
    return sentences


def key_points(argument: Dict[str, Any], limit: int = 4, width: int = 72) -> List[str]:
    """最多 4 条人类要点；display.key_points 优先，否则从 argument 按整句拆分。

    只在句末标点（。！？）切分，绝不把一句话从中间截断：单句超过 width 也整句
    保留；只有超过两倍 width 的超长句才用 detail 截断并保留省略号。整段只有一句
    时就只返回一条，不为了凑条数造碎片。
    """
    override = display_of(argument).get("key_points")
    if isinstance(override, (list, tuple)) and 2 <= len(override) <= limit:
        points = [detail(item, width) for item in override]
        if all(points):
            return points
    argument_text = prose(argument.get("argument"))
    if not argument_text:
        return []
    max_len = width * 2
    points: List[str] = []
    for sentence in split_sentences(argument_text):
        point = detail(sentence, max_len) if len(sentence) > max_len else sentence
        point = point.rstrip("，、；： ")
        if point and point not in points:
            points.append(point)
        if len(points) >= limit:
            break
    return points[:limit]


def evidence_view(argument: Dict[str, Any]) -> List[Dict[str, Any]]:
    """全部证据的阅读视图：claim 清洗 + 每条自己的锚点。"""
    result: List[Dict[str, Any]] = []
    for item in argument.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        claim = prose(item.get("claim"))
        if not claim:
            continue
        result.append({"claim": claim, "source_refs": [str(ref) for ref in item.get("source_refs") or []]})
    return result


def boundary_view(argument: Dict[str, Any], limit: int = 110) -> str:
    """边界层：有反证时明确标注它是「反证引文」，不是作者给出的适用边界。

    此前直接贴 counter_evidence 原句，读者（尤其手机上只扫常显层的人）会把它
    当成论点自身的边界声明。标注只改投影显示，JSON 里的证据与原文不动。
    """
    counter = argument.get("counter_evidence") or []
    if counter:
        first = counter[0] if isinstance(counter[0], dict) else {}
        claim = prose(first.get("claim"))
        reason = prose(first.get("reason"))
        body = detail(f"{claim}（{reason}）" if reason else claim, limit)
        return f"反证引文（原文另有相反或限定说法，核对后再用）：{body}"
    return "原文未登记明确反例；不要把沉默当成支持。"


def definition_of(concept: Dict[str, Any]) -> str:
    return prose(concept.get("definition"))
