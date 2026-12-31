"""HTML 导出：可分享、手机可读的单文件报告。

**为什么需要**：Markdown 在手机上不好看，也没法直接发给别人。HTML 是唯一
"点开就能读、还能转发"的形态。

设计约束：
- **单文件、零外部依赖**：CSS 内联，无 CDN、无 JS 框架（离线可开）；
- **手机优先**：窄屏可读，折叠块用原生 `<details>`；
- **证据可见**：每条论点带锚点，四色置信度一眼可辨；
- **诚实**：页首明示"工程门禁通过 ≠ 语义正确"，不包装成权威结论。
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Dict, List, Optional

from funnelread.core.store import sha256_file
from funnelread.projects.personal import PersonalProject

CONFIDENCE_CLASS = {"高": "conf-high", "中": "conf-mid", "低": "conf-low"}
STATEMENT_CLASS = {"原文主张": "stmt-original", "综合归纳": "stmt-synthesis", "解读": "stmt-reading"}

CSS = """
:root{--fg:#1a1a1a;--muted:#666;--line:#e3e3e3;--bg:#fff;--card:#fafafa;
--high:#1a7f37;--mid:#9a6700;--low:#b42318;--accent:#0b5fff}
@media(prefers-color-scheme:dark){:root{--fg:#e6e6e6;--muted:#9a9a9a;--line:#333;
--bg:#161616;--card:#1e1e1e;--high:#3fb950;--mid:#d29922;--low:#f85149;--accent:#6ea8ff}}
*{box-sizing:border-box}
body{margin:0;padding:16px;font:16px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",
"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;color:var(--fg);background:var(--bg);
max-width:820px;margin:0 auto}
h1{font-size:1.5rem;line-height:1.35;margin:.2em 0 .6em}
h2{font-size:1.15rem;margin:2em 0 .6em;padding-bottom:.3em;border-bottom:1px solid var(--line)}
h3{font-size:1rem;margin:1.4em 0 .4em}
.meta{color:var(--muted);font-size:.85rem;margin-bottom:1.2em}
.banner{background:var(--card);border-left:3px solid var(--accent);padding:.7em 1em;
margin:1em 0;font-size:.88rem;color:var(--muted);border-radius:0 4px 4px 0}
.arg{background:var(--card);border:1px solid var(--line);border-radius:8px;
padding:.9em 1em;margin:1em 0}
.arg h3{margin-top:0}
.tags{display:flex;flex-wrap:wrap;gap:.4em;margin:.5em 0}
.tag{font-size:.75rem;padding:.15em .55em;border-radius:99px;border:1px solid var(--line);
color:var(--muted);white-space:nowrap}
.conf-high{color:var(--high);border-color:var(--high)}
.conf-mid{color:var(--mid);border-color:var(--mid)}
.conf-low{color:var(--low);border-color:var(--low)}
.stmt-original{color:var(--accent);border-color:var(--accent)}
.stmt-synthesis,.stmt-reading{color:var(--mid);border-color:var(--mid)}
.claim{font-weight:600;margin:.3em 0 .6em}
details{margin:.5em 0;border-top:1px solid var(--line);padding-top:.5em}
summary{cursor:pointer;color:var(--muted);font-size:.88rem}
.ev{margin:.6em 0;padding-left:.8em;border-left:2px solid var(--line);font-size:.92rem}
.ref{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.78rem;
color:var(--accent);background:transparent;padding:0 .2em}
.empty{color:var(--muted);font-style:italic}
footer{margin:3em 0 2em;padding-top:1em;border-top:1px solid var(--line);
color:var(--muted);font-size:.8rem}
table{width:100%;border-collapse:collapse;font-size:.9rem;margin:.8em 0}
th,td{text-align:left;padding:.4em .6em;border-bottom:1px solid var(--line)}
"""


def render_html(project: PersonalProject, source_id: str, *,
                out: Optional[Path] = None) -> Dict:
    """把资产投影为单文件 HTML。返回 ``{path, sha256, bytes}``。"""
    asset_path = project.asset_path(source_id)
    if not asset_path.exists():
        raise FileNotFoundError(f"asset not assembled yet: {asset_path}")
    asset = json.loads(asset_path.read_text(encoding="utf-8"))
    doc = _render(asset, asset_sha256=sha256_file(asset_path))

    target = Path(out) if out else project.projections_dir() / source_id / "report.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(doc, encoding="utf-8")

    oid = project.store.put_bytes(target.read_bytes())
    project.store.link(source_id, "report.html", oid,
                       meta={"asset_sha256": sha256_file(asset_path), "format": "html"})
    return {"path": str(target), "sha256": sha256_file(target),
            "bytes": target.stat().st_size, "object_id": oid}


def _render(asset: Dict, *, asset_sha256: str) -> str:
    meta = asset.get("metadata") or {}
    title = meta.get("title", "精读报告")
    contract = meta.get("reading_contract") or {}
    coverage = meta.get("citation_coverage") or {}
    arguments = asset.get("core_arguments") or []

    parts: List[str] = [
        "<!doctype html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{_e(title)}</title>",
        f"<style>{CSS}</style></head><body>",
        f"<h1>{_e(title)}</h1>",
    ]

    # 元信息
    scope = contract.get("scope", "未声明")
    parts.append('<div class="meta">')
    parts.append(f"范围 {_e(scope)} · 论点 {len(arguments)} 条")
    if coverage.get("chapters_with_text"):
        parts.append(f" · 章节 {coverage.get('chapters_cited', 0)}/{coverage['chapters_with_text']} 被引用")
    parts.append(f" · 读者状态 {_e(meta.get('reader_status', 'not_tested'))}")
    parts.append("</div>")

    # 诚实声明
    parts.append('<div class="banner">'
                 '本报告由机器从结构化资产投影生成。工程门禁通过只说明结构与引用合规，'
                 '<strong>不等于语义正确</strong>；每条论点都可回到原文锚点核对。'
                 '</div>')

    # 核心问题与结论
    topic = asset.get("core_topic") or {}
    if topic.get("question"):
        parts.append("<h2>本书回答</h2>")
        parts.append(f"<p><strong>{_e(topic['question'])}</strong></p>")
        if topic.get("conclusion"):
            parts.append(f"<p>{_e(topic['conclusion'])}</p>")

    # 论点
    parts.append(f"<h2>核心论点（{len(arguments)}）</h2>")
    for index, argument in enumerate(arguments, start=1):
        parts.append(_argument_block(argument, index))

    # 关键概念
    concepts = asset.get("key_concepts") or []
    if concepts:
        parts.append("<h2>关键概念</h2>")
        for concept in concepts:
            parts.append(f"<p><strong>{_e(concept.get('term', ''))}</strong>："
                         f"{_e(concept.get('definition', ''))}</p>")

    # 局限
    limitations = asset.get("limitations") or []
    if limitations:
        parts.append("<h2>边界与局限</h2><ul>")
        for item in limitations:
            parts.append(f"<li>{_e(item.get('issue', ''))}"
                         f"（{_e(item.get('type', '局限'))}）</li>")
        parts.append("</ul>")

    parts.append("<footer>")
    parts.append(f"资产 {_e(meta.get('source_ids', ['?'])[0])} · schema "
                 f"{_e(str(asset.get('schema_version', '')))} · SHA256 "
                 f"<span class=\"ref\">{asset_sha256[:16]}</span><br>")
    parts.append("由 FunnelRead 生成；JSON 是唯一真源，本页是投影。")
    parts.append("</footer></body></html>")
    return "\n".join(parts)


def _argument_block(argument: Dict, index: int) -> str:
    confidence = argument.get("confidence", "未知")
    statement = argument.get("statement_type", "原文主张")
    conf_class = CONFIDENCE_CLASS.get(confidence, "")
    stmt_class = STATEMENT_CLASS.get(statement, "")
    refs = argument.get("source_refs") or []
    evidence = argument.get("evidence") or []
    basis = argument.get("basis_refs") or []
    section = " › ".join(argument.get("section_path") or [])

    out = ['<div class="arg">']
    out.append(f"<h3>{index}. {_e(_first_sentence(argument.get('argument', '')))}</h3>")
    out.append('<div class="tags">')
    out.append(f'<span class="tag {conf_class}">置信 {_e(confidence)}</span>')
    out.append(f'<span class="tag {stmt_class}">{_e(statement)}</span>')
    if section:
        out.append(f'<span class="tag">{_e(section)}</span>')
    out.append(f'<span class="tag">{len(refs)} 锚点 · {len(evidence)} 证据</span>')
    out.append("</div>")

    # 完整主张
    out.append("<details><summary>完整主张</summary>")
    out.append(f'<p class="claim">{_e(argument.get("argument", ""))}</p>')
    if argument.get("confidence_basis"):
        out.append(f'<p class="empty">置信依据：{_e(argument["confidence_basis"])}</p>')
    out.append("</details>")

    # 证据
    if evidence:
        out.append(f"<details><summary>证据与出处（{len(evidence)} 条）</summary>")
        for item in evidence:
            refs_text = " ".join(f'<span class="ref">{_e(r)}</span>'
                                 for r in item.get("source_refs", []))
            out.append(f'<div class="ev">{_e(item.get("claim", ""))}<br>{refs_text}</div>')
        out.append("</details>")

    if basis:
        out.append("<details><summary>归纳依据</summary>")
        out.append(" ".join(f'<span class="ref">{_e(r)}</span>' for r in basis))
        out.append("</details>")

    out.append("</div>")
    return "\n".join(out)


def _first_sentence(text: str, limit: int = 42) -> str:
    text = " ".join(str(text).split())
    for mark in ("。", "！", "？", ". ", "! ", "? "):
        pos = text.find(mark)
        if 0 < pos < limit:
            return text[: pos + 1]
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""))
