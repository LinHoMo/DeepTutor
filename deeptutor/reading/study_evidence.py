"""Find literal definition and exam-scope evidence in one reading material."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from heapq import merge
import re

from deeptutor.reading.knowledge_capture import _PLACEHOLDER
from deeptutor.reading.models import Annotation, ReadingError
from deeptutor.reading.search import DEFAULT_LIMIT
from deeptutor.reading.store import MAX_READ_CHARS, ReadingStore

_MAX_UNITS = 512
_MAX_CHARS = 1_000_000
_MAX_QUOTE = 200

_GREEK = {
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "epsilon": "ε",
    "zeta": "ζ",
    "eta": "η",
    "theta": "θ",
    "iota": "ι",
    "kappa": "κ",
    "lambda": "λ",
    "mu": "μ",
    "nu": "ν",
    "xi": "ξ",
    "omicron": "ο",
    "pi": "π",
    "rho": "ρ",
    "sigma": "σ",
    "tau": "τ",
    "upsilon": "υ",
    "phi": "φ",
    "chi": "χ",
    "psi": "ψ",
    "omega": "ω",
    "varepsilon": "ϵ",
    "varphi": "ϕ",
    "vartheta": "ϑ",
}
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SYMBOL = re.compile(
    r"(?P<base>\\[a-zA-Z]{2,12}|[a-zA-ZΑ-Ωα-ωϵϕϑ][a-zA-Z0-9]{0,2})"
    r"(?:_(?:\{(?P<braced>[a-zA-Z0-9]{1,8})\}|(?P<plain>[a-zA-Z0-9]{1,8}))"
    r"|(?P<sub>[₀-₉]{1,4}))?"
)
_LEFT = r"(?<![a-zA-Z0-9_\\Α-Ωα-ω])(?:\$|\\\(|\\mathrm\{)?"
_RIGHT = r"(?:\$|\\\)|\})?(?![a-zA-Z0-9_Α-Ωα-ω₀-₉])"
_DEFINITION = re.compile(
    _LEFT
    + _SYMBOL.pattern
    + _RIGHT
    + r"\s*(?:(?:表示|代表|定义为|称为|是指|指的是|为|是|——?|–|一{2,3}|[:：])\s*"
    r"(?!(?:何|否|什么|零|任意|不是|取值|见表))(?=[一-龯]{2}|[力功热质量角压高长宽度速熵](?:\s|[。；，,.]|$))"
    r"|(?i:denotes?|represents?|stands for|is defined as|is (?:a|an|the))\s+(?=[a-zA-Z]))"
)
_NOTATION = re.compile(r"(?:记作|记为|用符号|denoted by\s)\s*" + _LEFT + _SYMBOL.pattern + _RIGHT)
_SENTENCE_BREAK = re.compile(r"(?<=[。！？!?；;])|(?<=[.．])(?=\s)|\n")
_CLAUSE = re.compile(r"[^，,]+")

# Check uncertainty and history before positive claims such as “必考”.
_SIGNALS = {
    "可能考": re.compile(
        r"(?:不一定|未必|可能|也许|或许|有望|不确定|不保证|不见得|大概).{0,8}考(?!虑|生|场|研|前)"
        r"|(?:并非|不是|不代表|不算|不属于|不排除).{0,8}(?:必|会|一定)考"
        r"|(?:may|might)beon(?:the)?exam"
    ),
    "往年考过": re.compile(
        r"(?<![思参备研报])考过|(?:去年|往年|历年|每年|年年|上学期|上次|曾经|往届|前年|\d{4}年)"
        r".{0,12}(?:考了|考查了|出过|必考|常考|要考|会考)"
        r"|wason(?:lastyear's|theprevious)exam"
    ),
    "明确不考": re.compile(
        r"不(?:会|再)?考(?!虑|生|场|研|前)|(?:不|未)(?:在|属于?|列入|纳入|计入)(?:本次|期末)?考试范围|不作考查"
        r"|(?:willnotbe|won'tbe|isnot)on(?:the)?exam"
    ),
    "明确考": re.compile(
        r"(?:必|一定会?|肯定会?|会|(?<![主只需])要)考(?!虑|生|场|研|前)"
        r"|(?:列入|纳入|计入)(?:本次|期末)?考试范围"
        r"|willbeon(?:the)?exam"
    ),
    "仅强调": re.compile(r"(?:老师|教师|教授|课堂|反复|特别|再次|仅|只)强调|重点掌握|复习重点"),
}
_NOT_A_CLAIM = re.compile(
    r"[?？]|是否|会不会|考不考|考吗|没(?:有)?考过|未考过|不考过|不必考|没(?:有)?(?:明确)?说|不会不考"
)


def _canonical(match: re.Match[str]) -> str:
    base = match["base"]
    if base.startswith("\\"):
        name = base[1:]
        base = _GREEK.get(name.lower(), "")
        if name[0].isupper():
            base = base.upper()
    sub = match["plain"] or match["braced"] or match["sub"]
    if base and sub:
        return f"{base}_{sub.translate(_SUBSCRIPTS)}"
    return base


def _query_symbol(symbol: str) -> str:
    value = symbol.strip()
    if not value:
        return ""
    if len(value) <= 48:
        value = value.strip("$").removeprefix(r"\(").removesuffix(r"\)").strip()
        if value.startswith(r"\mathrm{") and value.endswith("}"):
            value = value[8:-1]
        match = _SYMBOL.fullmatch(value)
        if match and (key := _canonical(match)):
            return key
    raise ReadingError(r"请输入单个符号，例如 λ、\lambda 或 q_1。")


def _definitions(sentence: str, symbol: str) -> Iterator[tuple[str, str]]:
    if sentence.endswith(("?", "？")):
        return
    for pattern in (_DEFINITION, _NOTATION):
        for match in pattern.finditer(sentence):
            key = _canonical(match)
            if not key or (symbol and key != symbol):
                continue
            if key.lower() in {"it", "he", "she", "the", "we", "you", "lim", "sin", "cos", "tan"}:
                continue
            start = max(0, match.start() - 60)
            yield key, sentence[start : start + _MAX_QUOTE].strip()


def _signals(sentence: str, *, annotated: bool = False) -> Iterator[tuple[str, str]]:
    if sentence.endswith(("?", "？")):
        return
    for clause in _CLAUSE.finditer(sentence):
        # Never clip away a negation or hedge in a long clause.
        if len(clause[0]) > _MAX_QUOTE:
            continue
        text = re.sub(r"\s+", "", clause[0]).lower()
        if _NOT_A_CLAIM.search(text):
            continue
        if not annotated and re.fullmatch(r"(?:不考|必考|要考|会考|考过)[。；;.!！]?", text):
            continue
        for label, pattern in _SIGNALS.items():
            if pattern.search(text):
                yield label, clause[0].strip()
                break


def _sentences(text: str) -> Iterator[str]:
    # Split rather than substitute to preserve exact offsets in the original page.
    for part in _PLACEHOLDER.split(text):
        for sentence in _SENTENCE_BREAK.split(part):
            if sentence.strip():
                yield sentence.strip()


def _pages(locator: int, start: int, end: int, count: int, cross_chapter: bool) -> Iterator[int]:
    def distance(page: int) -> int:
        return abs(page - locator)

    yield from merge(range(locator, start - 1, -1), range(locator + 1, end + 1), key=distance)
    if cross_chapter:
        yield from merge(range(start - 1, 0, -1), range(end + 1, count + 1), key=distance)


def _add(rows: list[dict], row: dict) -> None:
    # The extra result records truncation without retaining a book's worth of evidence.
    if len(rows) <= DEFAULT_LIMIT and row not in rows:
        rows.append(row)


def study_evidence(
    store: ReadingStore, material_id: str, locator: int, *, start: int, end: int, symbol: str = ""
) -> dict:
    """Return source excerpts, with chapter-local claims and optional book-wide symbol lookup."""
    manifest = store.manifest(material_id)
    if not 1 <= start <= locator <= end <= manifest.unit_count:
        raise ReadingError("当前页或章节超出资料范围。")
    key = _query_symbol(symbol)
    annotations: dict[int, list[Annotation]] = defaultdict(list)
    for mark in store.annotations(material_id):
        if (
            start <= mark.locator <= end
            and mark.author == "user"
            and mark.note
            and mark.resolution == "resolved"
            and mark.material_revision == manifest.revision
        ):
            annotations[mark.locator].append(mark)

    definitions: list[dict] = []
    signals: list[dict] = []
    budget = _MAX_CHARS
    truncated = False
    pages = _pages(locator, start, end, manifest.unit_count, bool(key))
    for index, page in enumerate(pages):
        if index >= _MAX_UNITS or budget <= 0:
            truncated = True
            break
        raw = store.unit_text(material_id, page)
        text = raw[: min(MAX_READ_CHARS, budget)]
        budget -= len(text)
        truncated |= len(text) < len(raw)
        for mark in annotations.get(page, []):
            if mark.quote and (mark.quote not in text or _PLACEHOLDER.search(mark.quote)):
                continue
            note = mark.note[: min(MAX_READ_CHARS, budget)]
            budget -= len(note)
            truncated |= len(note) < len(mark.note)
            for sentence in _sentences(note):
                for label, clause in _signals(sentence, annotated=True):
                    _add(
                        signals,
                        {
                            "locator": page,
                            "label": label,
                            "quote": mark.quote[:_MAX_QUOTE],
                            "note": clause,
                            "source": "annotation",
                            "annotation_id": mark.annotation_id,
                        },
                    )
        for sentence in _sentences(text):
            for label, quote in _definitions(sentence, key):
                _add(
                    definitions,
                    {"locator": page, "label": label, "quote": quote, "source": "material"},
                )
            if start <= page <= end:
                for label, quote in _signals(sentence):
                    _add(
                        signals,
                        {"locator": page, "label": label, "quote": quote, "source": "material"},
                    )
        if len(definitions) > DEFAULT_LIMIT and (
            not start <= page <= end or len(signals) > DEFAULT_LIMIT
        ):
            break
    return {
        "definitions": definitions[:DEFAULT_LIMIT],
        "signals": signals[:DEFAULT_LIMIT],
        "truncated": truncated or max(len(definitions), len(signals)) > DEFAULT_LIMIT,
    }
