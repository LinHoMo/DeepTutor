#!/usr/bin/env python3
"""Render installable capability packs from ``capabilities.json``.

为什么需要这个脚本：审计层（``single/*.json``）回答"结论有没有出处"，
但它不可调用——没人知道什么时候该翻哪一条。本脚本把人工撰写的能力卡
（``packs/<category>/<Sxxx>/capabilities.json``）确定性地渲染成 Agent Skills
形态：``SKILL.md`` 只做路由，``capabilities/*.md`` 按需加载，章节索引只提供
锚点而不复制原文。

单一真源是 ``capabilities.json``；``SKILL.md`` 与卡片 Markdown 都是生成物，
手改会被下一次渲染覆盖。原文引用一律写成 ``Sxxx#Cxxx-Pxxxx`` 锚点。

用法：
    python scripts/export/build_pack.py --packs-dir packs/investing
    python scripts/export/build_pack.py --packs-dir packs/investing --results-dir project/investing
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.reading_view import prose  # noqa: E402

REQUIRED_CARD_KEYS = (
    "id",
    "name",
    "trigger",
    "do_not_trigger",
    "procedure",
    "prerequisites",
    "boundaries",
    "failure_modes",
    "evidence_refs",
    "related",
)

LIKE_RE = re.compile(r"^S\d{3}$")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def bullets(items: List[str], empty: str = "（无）") -> str:
    if not items:
        return f"- {empty}"
    return "\n".join(f"- {item}" for item in items)


def render_card(book: Dict, card: Dict) -> str:
    refs = "、".join(f"`{ref}`" for ref in card["evidence_refs"])
    related = "、".join(card["related"]) or "（无）"
    lines = [
        f"# {card['id']} {card['name']}",
        "",
        f"来源：{book['source_id']}《{book['title']}》　类别：{book['category']}",
        "",
        "## 何时用",
        bullets(card["trigger"]),
        "",
        "## 何时不要用",
        bullets(card["do_not_trigger"]),
        "",
        "## 步骤",
        "\n".join(f"{i}. {step}" for i, step in enumerate(card["procedure"], 1)),
        "",
        "## 前置条件",
        bullets(card["prerequisites"]),
        "",
        "## 边界",
        bullets(card["boundaries"]),
        "",
        "## 常见失败模式",
        bullets(card["failure_modes"]),
        "",
        "## 证据锚点",
        f"{refs}",
        "",
        "引用只写锚点，不复制原文；需要原句时按锚点回 `parents.jsonl` / `content.structured.md` 核对，",
        "回答中单条引文不超过 80 字。",
        "",
        f"相关卡片：{related}",
        "",
    ]
    return "\n".join(lines)


def render_skill(book: Dict, cards: List[Dict], chapter_index: bool) -> str:
    coverage = book.get("coverage_summary") or {}
    cov_text = ""
    if coverage:
        cov_text = (
            f"，覆盖 {coverage['carded']}/{coverage['arguments']} 条核心论点"
            f"（{coverage['not_carded']} 条标注为非能力项）"
        )
    desc = (
        f"当用户讨论{book['title']}相关的方法、判断或复盘，且需要可追溯的原文依据时使用；"
        f"提供 {len(cards)} 张能力卡{cov_text}（触发条件、步骤、边界、失败模式与证据锚点）。"
    )
    rows = ["| 卡片 | 名称 | 何时用（一句） |", "|---|---|---|"]
    for card in cards:
        rows.append(f"| `{card['id']}` | {card['name']} | {card['trigger'][0]} |")
    chapters = (
        "\n## 章节索引\n\n`chapters.md` 给出章节标题、页码范围与首段锚点；"
        "需要细节时按锚点回原文，不要在 pack 里找全文。\n"
        if chapter_index
        else ""
    )
    body = f"""---
name: FunnelRead-{book['category']}-{book['source_id']}
description: {desc}
version: 0.2.0
---

# {book['source_id']} 《{book['title']}》能力包

{book['one_line']}

## 何时读这个包

{bullets(book['when_to_read'])}

## 何时不要读

{bullets(book['when_not_to_read'])}

## 加载顺序

1. 本文件只做路由：按用户问题匹配下面表格中的卡片。
2. 命中后只读 `capabilities/<卡片 id>-*.md`，不要一次加载全部卡片。
3. 卡片里的 `evidence_refs` 是唯一引用来源；回答必须带锚点，且不得把原文整段搬进回答。

## 卡片索引

{chr(10).join(rows)}
{chapters}
## 输出约束

- 单条引文不超过 80 字，其余用转述并附锚点。
- 区分「原文方法」「综合归纳」「解读」，卡片已标注的不要改写层级。
- 不提供具体买卖建议、点位预测、收益承诺；这些属于边界外请求。
- 涉及杠杆、衍生品、控盘等历史手法时，只作风险与制度史说明，不给操作路径。

## 生成方式

本文件与 `capabilities/*.md` 由 `scripts/export/build_pack.py` 从 `capabilities.json` 渲染，
请勿手改；改卡片请改 JSON 后重跑脚本，并用 `scripts/export/check_pack.py` 校验。
"""
    return body


def render_index(
    category: str,
    books: List[Dict],
    cards_by_book: Dict[str, List[Dict]],
    boundaries: Dict | None = None,
) -> str:
    """索引完全由 category 与该类别的实际书目数据生成。

    以前这里写死了 "investing" 与 S001/S002 的选书规则，于是 classics 的索引
    也顶着 investing 的标题、指着不存在的书。标题、选书规则、边界都必须来自数据。
    """
    mismatched = [book["source_id"] for book in books if book.get("category") != category]
    if mismatched:
        raise SystemExit(
            f"{category} 索引与书目类别不一致：{'、'.join(mismatched)} 的 capabilities.json category 不是 {category}"
        )

    rows = ["| 书 | 一句话 | 卡片数 | 论点覆盖 | 何时优先用 |", "|---|---|---|---|---|"]
    for book in books:
        cov = book.get("coverage_summary") or {}
        cov_text = f"{cov['carded']}/{cov['arguments']}" if cov else "—"
        when = book.get("when_to_read") or []
        when_text = when[0] if when else book.get("one_line", "—")
        rows.append(
            f"| {book['source_id']}《{book['title']}》 | {book['one_line']} | "
            f"{len(cards_by_book[book['source_id']])} | {cov_text} | {when_text} |"
        )

    rules = []
    for book in books:
        when = book.get("when_to_read") or []
        scenarios = "」「".join(when[:2]) or book.get("one_line", "")
        rules.append(f"- 问「{scenarios}」→ 优先 {book['source_id']}《{book['title']}》。")
    if len(books) > 1:
        rules.append("- 跨书问题先各读一张卡，再并列呈现，不要合并成一条结论。")
    else:
        rules.append(f"- 本类别当前只有 {len(books)} 本书：仍按卡片路由，先匹配卡片再按锚点回原文核对。")

    boundary_lines = []
    if boundaries:
        message = (boundaries.get("message") or "").strip()
        if message:
            boundary_lines.append(f"- 命中边界时的答复口径（`boundaries.json`）：{message}")
        terms = boundaries.get("terms") or []
        if terms:
            boundary_lines.append(f"- 明确排除的请求：{'、'.join(terms)}。")
    boundary_lines.append("- 每本书的具体边界见 `<Sxxx>/SKILL.md` 的输出约束与卡片的「边界」「何时不要用」。")
    boundary_lines.append("- 所有结论必须带 `Sxxx#Cxxx-Pxxxx` 锚点；无锚点的内容不得作为本项目产出。")

    return f"""# {category} 能力包索引

同一类别的书放在同一目录，每本书一个子目录，互不覆盖。

{chr(10).join(rows)}

## 选书规则

{chr(10).join(rules)}

## 边界

{chr(10).join(boundary_lines)}
"""


def render_glossary(book: Dict, asset_path: Path | None) -> str:
    if not asset_path or not asset_path.is_file():
        return ""
    asset = read_json(asset_path)
    concepts = asset.get("key_concepts") or []
    lines = [f"# {book['source_id']}《{book['title']}》术语表", "", "术语只给释义与锚点，不复制原文。", ""]
    for item in concepts:
        refs = "、".join(f"`{ref}`" for ref in item.get("source_refs", []))
        lines.append(f"## {item['term']}")
        lines.append("")
        lines.append(item["definition"])
        lines.append("")
        lines.append(f"锚点：{refs or '（无）'}")
        lines.append("")
    return "\n".join(lines)


def derive_chapters(parents_path: Path) -> str:
    if not parents_path.is_file():
        return ""
    rows = ["| 章 | 标题链 | 页 | 首段锚点 |", "|---|---|---|---|"]
    seen = set()
    for line in parents_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        chapter_id = row.get("chapter_id", "")
        if chapter_id in seen:
            continue
        seen.add(chapter_id)
        pages = row.get("pages") or []
        page_text = f"{min(pages)}–{max(pages)}" if pages else "—"
        first_ref = (row.get("source_refs") or [""])[0]
        # 标题链来自提取层，可能带未闭合引号或 OCR 页码标记；只做展示级清洗。
        title = prose(row.get("section_path_text") or row.get("chapter_title") or "")
        title = title.replace("|", "\\|")
        rows.append(f"| {chapter_id} | {title} | {page_text} | `{first_ref}` |")
    header = [
        "# 章节索引",
        "",
        "只提供章节标题、页码范围与首段锚点；正文不复制进 pack。",
        "需要细节时按锚点回 `parents.jsonl` 或 `content.structured.md`。",
        "",
    ]
    return "\n".join(header + rows) + "\n"


def build_book(book_dir: Path, results_dir: Path | None) -> Dict:
    caps = read_json(book_dir / "capabilities.json")
    book = {
        "source_id": caps["source_id"],
        "title": caps["title"],
        "category": caps["category"],
        "one_line": caps["one_line"],
        "when_to_read": caps["when_to_read"],
        "when_not_to_read": caps["when_not_to_read"],
    }
    cards = caps["cards"]
    ids = set()
    for card in cards:
        for key in REQUIRED_CARD_KEYS:
            if key not in card:
                raise SystemExit(f"{book_dir.name}: 卡片 {card.get('id')} 缺字段 {key}")
        if card["id"] in ids:
            raise SystemExit(f"{book_dir.name}: 卡片 id 重复 {card['id']}")
        ids.add(card["id"])
        if not card["do_not_trigger"]:
            raise SystemExit(
                f"{book_dir.name}: 卡片 {card['id']} 没有 do_not_trigger；写不出不触发条件就不许立卡"
            )

    card_dir = book_dir / "capabilities"
    for old in card_dir.glob("*.md"):
        old.unlink()
    for card in cards:
        slug = re.sub(r"[\s/\\:]+", "-", card["name"])
        write_text(card_dir / f"{card['id']}-{slug}.md", render_card(book, card))

    asset_path = results_dir / caps["asset"] if (results_dir and caps.get("asset")) else None
    coverage_summary = None
    if asset_path and asset_path.is_file() and caps.get("coverage"):
        asset = read_json(asset_path)
        argument_ids = {row["argument_id"] for row in asset.get("core_arguments", [])}
        carded = {aid for card in cards for aid in card.get("argument_ids", [])}
        not_carded = {row["argument_id"] for row in caps["coverage"].get("not_carded", [])}
        coverage_summary = {
            "arguments": len(argument_ids),
            "carded": len(carded & argument_ids),
            "not_carded": len(not_carded & argument_ids),
            "ratio": round(len(carded & argument_ids) / len(argument_ids), 3) if argument_ids else 0.0,
        }
    book["coverage_summary"] = coverage_summary

    chapter_md = ""
    if results_dir:
        parents_candidates = sorted(results_dir.glob("extracted/*/parents.jsonl"))
        for candidate in parents_candidates:
            manifest = candidate.parent / "manifest.json"
            if manifest.is_file():
                data = read_json(manifest)
                if data.get("source_id") == book["source_id"]:
                    chapter_md = derive_chapters(candidate)
                    break
    if chapter_md:
        write_text(book_dir / "chapters.md", chapter_md)

    write_text(book_dir / "SKILL.md", render_skill(book, cards, bool(chapter_md)))

    glossary = render_glossary(book, asset_path)
    if glossary:
        write_text(book_dir / "glossary.md", glossary)
    return {"book": book, "cards": cards}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packs-dir", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, default=None)
    args = parser.parse_args()

    packs_dir: Path = args.packs_dir
    results_dir = args.results_dir
    if results_dir and not results_dir.is_dir():
        raise SystemExit(f"results-dir 不存在：{results_dir}")

    built = []
    cards_by_book: Dict[str, List[Dict]] = {}
    for book_dir in sorted(packs_dir.iterdir()):
        if not book_dir.is_dir() or LIKE_RE.match(book_dir.name) is None:
            continue
        if not (book_dir / "capabilities.json").is_file():
            continue
        result = build_book(book_dir, results_dir)
        built.append(result["book"])
        cards_by_book[result["book"]["source_id"]] = result["cards"]

    if not built:
        raise SystemExit(f"{packs_dir} 下没有找到 <Sxxx>/capabilities.json")

    boundaries_path = packs_dir / "boundaries.json"
    boundaries = read_json(boundaries_path) if boundaries_path.is_file() else None
    if boundaries and boundaries.get("category") not in (None, packs_dir.name):
        raise SystemExit(
            f"{boundaries_path} 的 category={boundaries.get('category')} 与目录 {packs_dir.name} 不一致"
        )
    write_text(packs_dir / "INDEX.md", render_index(packs_dir.name, built, cards_by_book, boundaries))

    total_cards = sum(len(cards) for cards in cards_by_book.values())
    sizes = []
    for book in built:
        book_dir = packs_dir / book["source_id"]
        skill_chars = len((book_dir / "SKILL.md").read_text(encoding="utf-8"))
        card_chars = sum(len(p.read_text(encoding="utf-8")) for p in (book_dir / "capabilities").glob("*.md"))
        sizes.append(f"{book['source_id']}: SKILL.md {skill_chars} 字符 / 卡片合计 {card_chars} 字符")
    print(f"books={len(built)} cards={total_cards}")
    for line in sizes:
        print(f"  {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
