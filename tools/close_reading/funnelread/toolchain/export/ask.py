#!/usr/bin/env python3
"""Ask the corpus: paragraph-level retrieval with stable anchors.

为什么需要这个脚本：资产（JSON）回答"结论有出处"，但没人能随口问"书里关于
止损怎么说的"。本脚本把 ``content*.md`` 拆成段落级索引（SQLite FTS5），
返回原文段落 + ``Sxxx#Cxxx-Pxxxx`` 锚点 + 页码，**不生成结论**——避免把
"可审计引用"退化成无源摘要。

实现选择：FTS5 的 trigram 分词器对中文有效（unicode61 会把整句当一个词）。
查询短于 3 字时退回 LIKE，保证"止损"这类两字词也能用。

用法：
    python scripts/export/ask.py index --results-dir project/investing
    python scripts/export/ask.py query --results-dir project/investing "止损" --top 5
    python scripts/export/ask.py query --results-dir project/investing "杠杆" --source S002
    python scripts/export/ask.py query --results-dir project/investing "止损" --with-arguments
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional

CHAPTER = re.compile(r"<!--\s*(S\d{3}#C\d{3})\s*-->")
PARAGRAPH = re.compile(r"<!--\s*(S\d{3}#C\d{3}-P\d{4})\s*-->")
PAGE = re.compile(r"<!--\s*(?:Page|pages:|page:)\s*[:=#]?\s*([0-9]+)")

SNIPPET = 160


def discover_contents(results_dir: Path) -> List[Path]:
    contents = []
    for manifest in sorted(results_dir.glob("extracted/*/manifest.json")):
        content = manifest.parent / "content.md"
        if content.is_file():
            contents.append(content)
    return contents


def load_section_map(results_dir: Path) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for parents in results_dir.glob("extracted/*/parents.jsonl"):
        for line in parents.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            chapter_id = row.get("chapter_id")
            if not chapter_id:
                continue
            value = row.get("section_path_text") or row.get("chapter_title") or ""
            source_id = row.get("source_id") or ""
            mapping.setdefault(chapter_id, value)
            if source_id:
                mapping.setdefault(f"{source_id}#{chapter_id}", value)
    return mapping


def load_argument_index(results_dir: Path) -> Dict[str, List[Dict]]:
    """把 single/*.json 里已有的论点映射成“锚点 -> 论点卡”。

    只逐字复制 JSON 里已存在的值：不调用模型、不生成新论点、不改写原文。
    论点与锚点的关联条件是：锚点出现在该论点的 ``source_refs`` 或任意
    ``evidence[].source_refs`` 中。single 目录缺失或 JSON 损坏时返回空映射。
    """
    index: Dict[str, List[Dict]] = {}
    single_dir = results_dir / "single"
    if not single_dir.is_dir():
        return index
    for path in sorted(single_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for argument in data.get("core_arguments", []) or []:
            if not isinstance(argument, dict):
                continue
            refs = set()
            for ref in argument.get("source_refs") or []:
                if isinstance(ref, str):
                    refs.add(ref)
            for evidence in argument.get("evidence") or []:
                if not isinstance(evidence, dict):
                    continue
                for ref in evidence.get("source_refs") or []:
                    if isinstance(ref, str):
                        refs.add(ref)
            if not refs:
                continue
            card: Dict = {
                "argument_id": argument.get("argument_id"),
                "statement_type": argument.get("statement_type"),
                "argument": argument.get("argument"),
                "source_refs": argument.get("source_refs") or [],
            }
            for key in ("boundary", "counter_evidence"):
                if key in argument:
                    card[key] = argument[key]
            for ref in refs:
                index.setdefault(ref, []).append(dict(card))
    return index


def paragraphs(path: Path) -> List[Dict]:
    rows: List[Dict] = []
    chapter = ""
    page = 0
    ref = ""
    buffer: List[str] = []

    def flush():
        text = "\n".join(line.strip() for line in buffer if line.strip()).strip()
        if text and ref:
            rows.append({"ref": ref, "source_id": ref.split("#", 1)[0], "chapter": chapter, "page": page, "text": text})

    for line in path.read_text(encoding="utf-8").splitlines():
        match_para = PARAGRAPH.search(line)
        match_page = PAGE.search(line)
        match_chapter = CHAPTER.search(line)
        if match_para:
            flush()
            buffer = []
            ref = match_para.group(1)
            continue
        if match_page:
            flush()
            buffer = []
            page = int(match_page.group(1))
            continue
        if match_chapter:
            flush()
            buffer = []
            chapter = match_chapter.group(1)
            continue
        if line.strip().startswith("<!--"):
            continue
        buffer.append(line)
    flush()
    return rows


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def build(results_dir: Path, db_path: Path) -> Dict:
    conn = connect(db_path)
    conn.execute("DROP TABLE IF EXISTS docs_fts")
    conn.execute("DROP TABLE IF EXISTS docs")
    conn.execute(
        "CREATE TABLE docs (ref TEXT PRIMARY KEY, source_id TEXT, chapter TEXT, page INTEGER, section_path TEXT, text TEXT)"
    )
    tokenizer = "trigram"
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE docs_fts USING fts5(text, content='docs', content_rowid='rowid', tokenize='trigram')"
        )
    except sqlite3.OperationalError:
        tokenizer = "unicode61"
        conn.execute(
            "CREATE VIRTUAL TABLE docs_fts USING fts5(text, content='docs', content_rowid='rowid')"
        )
    sections = load_section_map(results_dir)
    total = 0
    for content in discover_contents(results_dir):
        for row in paragraphs(content):
            conn.execute(
                "INSERT OR REPLACE INTO docs (ref, source_id, chapter, page, section_path, text) VALUES (?,?,?,?,?,?)",
                (row["ref"], row["source_id"], row["chapter"], row["page"], sections.get(row["chapter"], ""), row["text"]),
            )
            total += 1
    conn.execute("INSERT INTO docs_fts (rowid, text) SELECT rowid, text FROM docs")
    conn.commit()
    conn.close()
    return {"db": str(db_path), "paragraphs": total, "tokenizer": tokenizer}


def search(
    results_dir: Path,
    query: str,
    db_path: Path,
    top: int = 5,
    source: Optional[str] = None,
    with_arguments: bool = False,
) -> Dict:
    argument_index: Dict[str, List[Dict]] = {}
    if with_arguments:
        argument_index = load_argument_index(results_dir)
    if not db_path.is_file():
        build(results_dir, db_path)
    conn = connect(db_path)
    conn.row_factory = sqlite3.Row
    sql_base = (
        "SELECT d.ref, d.source_id, d.chapter, d.page, d.section_path, d.text "
        "FROM docs_fts JOIN docs d ON d.rowid = docs_fts.rowid "
    )
    params: List = []
    try:
        if len(re.sub(r"\s", "", query)) >= 3:
            where = "WHERE docs_fts MATCH ?"
            params.append('"' + query.replace('"', '""') + '"')
            order = "ORDER BY rank"
        else:
            where = "WHERE d.text LIKE ?"
            params.append(f"%{query}%")
            order = "ORDER BY d.page"
    except sqlite3.OperationalError:
        where = "WHERE d.text LIKE ?"
        params.append(f"%{query}%")
        order = "ORDER BY d.page"
    if source:
        where += " AND d.source_id = ?"
        params.append(source)
    rows = []
    try:
        cursor = conn.execute(f"{sql_base}{where} {order} LIMIT ?", params + [top])
        for row in cursor.fetchall():
            text = row["text"].replace("\n", " ")
            item = {
                "ref": row["ref"],
                "source_id": row["source_id"],
                "page": row["page"],
                "section_path": row["section_path"],
                "snippet": text[:SNIPPET] + ("…" if len(text) > SNIPPET else ""),
            }
            if with_arguments:
                item["arguments"] = argument_index.get(row["ref"], [])
            rows.append(item)
    except sqlite3.OperationalError as error:
        conn.close()
        return {"query": query, "error": str(error), "results": []}
    conn.close()
    return {
        "query": query,
        "results": rows,
        "note": "只返回原文段落与锚点，不生成结论；需要解释时把 ref 交给能力卡或模型，并保留锚点。",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    index_parser = sub.add_parser("index", help="重建段落索引")
    index_parser.add_argument("--results-dir", type=Path, required=True)
    index_parser.add_argument("--db", type=Path, default=None)
    query_parser = sub.add_parser("query", help="检索段落")
    query_parser.add_argument("--results-dir", type=Path, required=True)
    query_parser.add_argument("--db", type=Path, default=None)
    query_parser.add_argument("text")
    query_parser.add_argument("--top", type=int, default=5)
    query_parser.add_argument("--source", default=None)
    query_parser.add_argument(
        "--with-arguments",
        action="store_true",
        help="为命中锚点附带 single/*.json 中已有的论点卡（不生成新结论）",
    )
    args = parser.parse_args()

    results_dir: Path = args.results_dir.resolve()
    db_path = args.db.resolve() if args.db else results_dir / "quality" / "ask-index.sqlite"
    if args.command == "index":
        print(json.dumps(build(results_dir, db_path), ensure_ascii=False, indent=2))
        return 0
    print(
        json.dumps(
            search(results_dir, args.text, db_path, args.top, args.source, args.with_arguments),
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
