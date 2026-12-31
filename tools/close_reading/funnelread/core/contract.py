"""阅读契约（reading_contract）：范围诚实条款的机器可判定形式。

契约回答一个问题：**这本书承诺读到什么程度**。``scope=full`` 要求 100% 有正文
章节读并处置；``scope=thematic`` 要求目标章节 100% 读，范围外逐章透明标注。
本模块只做判定，不生成处置——处置由阅读执行体（agent / 人 / 确定性读取器）
产出，经 ``engine.disposition`` 反推与 ``core.gates`` 校验。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# 与 output-schema.json 的 enums 对齐
SCOPES = ("full", "thematic")
READING_MODES = ("fresh", "incremental", "legacy")
DISPOSITIONS = (
    "read_cited",
    "read_background",
    "read_excluded",
    "not_read",
    "inherited_unverified",
    "empty",
)
# full 合格线：这些状态不允许出现在任何有正文章节
FULL_FORBIDDEN = ("not_read", "inherited_unverified")
# thematic 范围外允许的状态
THEMATIC_OUTSIDE_ALLOWED = ("not_read", "inherited_unverified", "read_excluded", "empty")


@dataclass
class ChapterDisposition:
    """单章阅读处置：读了没有、怎么读的、为什么。"""

    chapter_id: str
    status: str
    reason: str = ""
    claim_count: int = 0

    def __post_init__(self) -> None:
        if self.status not in DISPOSITIONS:
            raise ValueError(f"invalid disposition status: {self.status!r}")


@dataclass
class ReadingContract:
    """一次阅读的范围承诺。"""

    scope: str
    reading_mode: str = "fresh"
    target_chapters: List[str] = field(default_factory=list)
    target_themes: List[str] = field(default_factory=list)
    source_manifest_sha256: str = ""

    def __post_init__(self) -> None:
        if self.scope not in SCOPES:
            raise ValueError(f"invalid scope: {self.scope!r}")
        if self.reading_mode not in READING_MODES:
            raise ValueError(f"invalid reading_mode: {self.reading_mode!r}")

    def to_dict(self) -> Dict:
        return {
            "scope": self.scope,
            "reading_mode": self.reading_mode,
            "target_chapters": list(self.target_chapters),
            "target_themes": list(self.target_themes),
            "source_manifest_sha256": self.source_manifest_sha256,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "ReadingContract":
        return cls(
            scope=data["scope"],
            reading_mode=data.get("reading_mode", "fresh"),
            target_chapters=list(data.get("target_chapters", [])),
            target_themes=list(data.get("target_themes", [])),
            source_manifest_sha256=data.get("source_manifest_sha256", ""),
        )


@dataclass
class ContractReport:
    """契约判定结果。``violations`` 非空 = 契约未满足。"""

    ok: bool
    violations: List[str] = field(default_factory=list)
    reviews: List[str] = field(default_factory=list)
    stats: Dict = field(default_factory=dict)


def validate_reading_contract(
    contract: ReadingContract,
    dispositions: List[ChapterDisposition],
    chapters_with_text: Dict[str, int],
    claim_inventory: Optional[Dict[str, int]] = None,
    *,
    cited_chapters: Optional[List[str]] = None,
) -> ContractReport:
    """判定阅读契约是否被真实履行。

    参数：
    - ``contract``: 资产声明的契约。
    - ``dispositions``: 逐章处置记录。
    - ``chapters_with_text``: ``{chapter_id: 段落数}``，有正文章节全集。
    - ``claim_inventory``: ``{chapter_id: 章节 claim 数}``，用于 claim 转化检查。
    - ``cited_chapters``: 资产实际引用的章节（反推 read_cited 一致性用）。
    """
    violations: List[str] = []
    reviews: List[str] = []
    by_chapter = {d.chapter_id: d for d in dispositions}
    text_chapters = set(chapters_with_text)
    dispositioned = set(by_chapter)

    missing = sorted(text_chapters - dispositioned)
    extra = sorted(dispositioned - text_chapters)
    if missing:
        violations.append(f"未处置的有正文章节: {', '.join(missing)}")
    if extra:
        violations.append(f"处置了不存在的章节: {', '.join(extra)}")

    read_states = ("read_cited", "read_background", "read_excluded")
    if contract.scope == "full":
        for cid in sorted(text_chapters):
            disp = by_chapter.get(cid)
            if disp is None:
                continue
            if disp.status in FULL_FORBIDDEN:
                violations.append(f"full 契约下 {cid} 状态为 {disp.status}")
            if disp.status not in read_states and disp.status != "empty":
                # 已在上面覆盖 not_read/inherited_unverified；空章另行报告
                pass
        empty_ok = {cid for cid, count in chapters_with_text.items() if count == 0}
        for cid, disp in by_chapter.items():
            if disp.status == "empty" and cid not in empty_ok and cid in text_chapters:
                violations.append(f"{cid} 标 empty 但有正文")
    else:  # thematic
        for cid in contract.target_chapters:
            if cid not in text_chapters:
                violations.append(f"目标章节 {cid} 不存在于正文章节")
                continue
            disp = by_chapter.get(cid)
            if disp is None:
                violations.append(f"目标章节 {cid} 未处置")
            elif disp.status not in read_states:
                violations.append(f"目标章节 {cid} 未读完（{disp.status}）")
        for cid, disp in by_chapter.items():
            if cid in text_chapters and cid not in contract.target_chapters:
                if disp.status not in THEMATIC_OUTSIDE_ALLOWED:
                    reviews.append(f"范围外章节 {cid} 标为 {disp.status}（允许但需说明理由）")

    # read_cited 与实际引用一致性：标了 read_cited 就必须有论点引用它
    if cited_chapters is not None:
        cited = set(cited_chapters)
        for cid, disp in by_chapter.items():
            if disp.status == "read_cited" and cid not in cited and cid in text_chapters:
                violations.append(f"{cid} 标 read_cited 但没有论点引用它")
            if disp.status != "read_cited" and cid in cited and disp.status in (
                "read_background",
                "read_excluded",
                "not_read",
                "inherited_unverified",
            ):
                reviews.append(f"{cid} 有引用但处置为 {disp.status}（处置应由锚点反推）")

    # claim 转化检查：某章 claim 多却零引用时必须给具体理由
    if claim_inventory:
        for cid, claims in sorted(claim_inventory.items()):
            disp = by_chapter.get(cid)
            if disp and disp.status == "read_background" and claims >= 3:
                if not disp.reason or _TEMPLATE_RE.match(disp.reason):
                    reviews.append(f"{cid} 有 {claims} 条 claim 却零引用，理由缺失或为模板句")

    read_count = sum(1 for d in dispositions if d.status in read_states)
    stats = {
        "chapters_with_text": len(text_chapters),
        "dispositioned": len(dispositioned & text_chapters),
        "read_total": read_count,
        "read_cited": sum(1 for d in dispositions if d.status == "read_cited"),
        "read_background": sum(1 for d in dispositions if d.status == "read_background"),
        "read_excluded": sum(1 for d in dispositions if d.status == "read_excluded"),
        "not_read": sum(1 for d in dispositions if d.status == "not_read"),
        "inherited_unverified": sum(1 for d in dispositions if d.status == "inherited_unverified"),
    }
    return ContractReport(ok=not violations, violations=violations, reviews=reviews, stats=stats)


_TEMPLATE_RE = __import__("re").compile(r"^(短章|引用率低|结集|天然偏低)[。.]?$")
