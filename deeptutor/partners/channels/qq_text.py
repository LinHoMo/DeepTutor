"""Render study replies for QQ's plain text transport."""

import re

from defusedxml.ElementTree import fromstring
from latex2mathml.converter import convert

_SUPER = str.maketrans("0123456789+-=()in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿ")
_SUB = str.maketrans("0123456789+-=()in", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ᵢₙ")
_FORMULA = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]|\\\((.+?)\\\)|(?<!\\)\$([^$\n]+?)\$", re.S)


def _part(text):
    return text if re.fullmatch(r"(?:[0-9]+|[^\W0-9_][⁰¹²³⁴⁵⁶⁷⁸⁹]*)", text) else f"({text})"


def _index(text, upper):
    if re.fullmatch(r"[0-9+=()in-]+", text):
        return text.translate(_SUPER if upper else _SUB)
    return ("^" if upper else "_") + _part(text)


def _math(node):
    tag = node.tag.split("}")[-1]
    parts = [_math(child) for child in node]
    if tag == "mfrac":
        return _part(parts[0]) + "/" + _part(parts[1])
    if tag == "msqrt":
        return "√" + _part("".join(parts))
    if tag == "mroot":
        return _part(parts[0]) + "^(1/" + _part(parts[1]) + ")"
    if tag in {"msub", "munder"} and parts[0] == "lim":
        return "lim(" + parts[1] + ") "
    if tag in {"msup", "msub", "munder", "mover", "msubsup", "munderover"}:
        if tag == "mover":
            return _part(parts[0]) + {"¯": "̅", "→": "⃗", "^": "̂"}.get(parts[1], parts[1])
        result = parts[0] + _index(parts[1], tag == "msup")
        return result + _index(parts[2], True) if len(parts) == 3 else result
    if tag == "mtable":
        return "\n" + "\n".join(parts) + "\n"
    if tag == "mtr":
        return "  ".join(parts)
    if tag == "mspace":
        return " "
    if tag in {"mi", "mo", "mn", "mtext"}:
        token = node.text or ""
        if token in {"+", "−", "=", "≠", "≤", "≥", "<", ">", "∪", "∩", "∣"}:
            return " " + token.replace("∣", "|") + " "
        return token
    if tag not in {"math", "mrow", "mstyle", "mtd", "mpadded"}:
        raise ValueError(tag)
    return "".join(parts)


def _formula(match):
    raw = next(group for group in match.groups() if group is not None).strip()
    if not raw or len(raw) > 4096:
        return match[0]
    try:
        text = _math(fromstring(convert(raw)))
        text = re.sub(r"[ \t]+", " ", text).strip()
        text = re.sub(r"(sin|cos|tan|log|ln|ker|im)([⁰¹²³⁴⁵⁶⁷⁸⁹]*)(?=[a-zA-Z])", r"\1\2 ", text)
        if not text or "\\" in text or "□" in text:
            return raw
        return text
    except Exception:
        # A malformed or unsupported equation must never drop the entire reply.
        return raw


def plain_reply(text: str) -> str:
    chunks = re.split(r"(```[\s\S]*?```|`[^`\n]*`)", text)
    for index, part in enumerate(chunks):
        if index % 2:
            if part.startswith("```"):
                chunks[index] = re.sub(r"^```[^\n]*\n", "", part[:-3])
            else:
                chunks[index] = part[1:-1]
            continue
        part = re.sub(r"(?m)^#{1,6}\s+", "", part)
        part = re.sub(r"\*\*([^\n]+?)\*\*", r"\1", part)
        part = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 \2", part)
        part = _FORMULA.sub(_formula, part)
        part = re.sub(r"(?m)^第\s*(\d+)\s*题[（(]([^）)\n]+)[）)]", r"【第\1题 · \2】", part)
        chunks[index] = part
    text = re.sub(r"\[\[answer:[\w.-]+\]\]", "", "".join(chunks), flags=re.I)
    return re.sub(r"\n(?:[ \t]*\n){2,}", "\n\n", text).strip()


_NUMBERS = {char: n for n, char in enumerate("零一二三四五六七八九十")}
_NUMBERS["两"] = 2
_NUM = r"(?:[1-9][0-9]?|[一二两三四五六七八九十])"
_HEADER = re.compile(
    r"(?m)^[ \t]*(?:【|\*\*)?第\s*(?P<num>" + _NUM + r")\s*题(?:[ \t]*[·（(:：、.】]|[ \t]*$)"
)
_RESEND = re.compile(
    r"重发|重发给|再发|重新发|重新给|发一遍|再给我发|原样发|重新贴|再贴|重新把|再把|再看一遍"
)


def _number(value: str) -> int:
    return int(value) if value.isdigit() else _NUMBERS[value]


def original_questions(request: str, records: list[dict]) -> str | None:
    """Resend numbered exercises from this thread, never answers drafted for a resend."""
    text = request.strip()
    if len(text) > 65 or "题" not in text or not _RESEND.search(text):
        return None
    if re.search(
        r"答案|解题|思路|解析|讲解|换|修改|改编|新出|再出|不要发|别发|不用发|翻译|发到|发给(?!我)",
        text,
    ):
        return None
    numbered = re.search(
        r"第\s*(" + _NUM + r")(?:\s*(?:至|到|[-–~])\s*第?\s*(" + _NUM + r"))?\s*题", text
    )
    amount = re.search(r"(" + _NUM + r")\s*道题", text)
    if numbered:
        first = _number(numbered[1])
        last = _number(numbered[2] or numbered[1])
        if last < first:
            return None
    elif amount:
        first, last = 1, _number(amount[1])
    elif re.search(r"原题|全部|刚才|所有|上面|之前|刚刚", text):
        first, last = 1, None
    else:
        return None
    found = {}
    previous = ""
    for record in records:
        if record.get("channel") != "qq":
            continue
        body = record.get("content", "")
        if record["role"] == "user":
            previous = body
            continue
        if record["role"] != "assistant" or (_RESEND.search(previous) and "题" in previous):
            continue
        if "第" not in body or "题" not in body:
            continue
        body = plain_reply(body)
        headers = list(_HEADER.finditer(body))
        if not headers or re.search(r"解答|逐题批改|正确答案|你的答案", body):
            continue
        if _number(headers[0]["num"]) == 1 and (
            len(headers) > 1 or re.search(r"出题|出.*道|考考|新一组", previous)
        ):
            found.clear()
        for i, header in enumerate(headers):
            number = _number(header["num"])
            end = headers[i + 1].start() if i + 1 < len(headers) else len(body)
            part = body[header.start() : end].strip()
            if i + 1 == len(headers):
                part = re.split(
                    r"\n\s*\n(?=答完|做完|八道都|你可以|先做|你先|挑一|想换|写完)", part
                )[0]
            found.setdefault(number, part)
    if not found:
        return None
    wanted = range(first, (last or max(found)) + 1)
    missing = [str(i) for i in wanted if i not in found]
    if missing:
        return "这段对话里没找到第" + "、".join(missing) + "题的完整原文。能给我一个题干关键词吗？"
    return "\n\n".join(found[i] for i in wanted)
