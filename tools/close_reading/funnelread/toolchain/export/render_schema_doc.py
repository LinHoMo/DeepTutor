#!/usr/bin/env python3
"""从 references/output-schema.json 生成 output-schema.md 的枚举段，防止文档与校验器漂移。

用法：
    python -m funnelread tool run schema-doc            # 重写文档中的生成段
    python -m funnelread tool run schema-doc --check    # 只校验，不一致则退出码 1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.schema import load_schema  # noqa: E402

BEGIN = "<!-- BEGIN:SCHEMA-BLOCK（由 funnelread/toolchain/export/render_schema_doc.py 生成，勿手改） -->"
END = "<!-- END:SCHEMA-BLOCK -->"
DOC_PATH = Path(__file__).resolve().parents[3] / "references" / "output-schema.md"

ENUM_TITLES = {
    "mode": "`mode`",
    "text_type": "`metadata.text_type`",
    "extraction_status": "`metadata.extraction_status`",
    "action_basis": "`action_guide[].basis`",
    "limitation_type": "`limitations[].type`",
    "relationship_type": "`category_list[].relationships[].type`",
    "confidence": "`confidence`",
    "evidence_type": "`evidence_type`",
    "consensus_independence": "`consensus_lib[].independence`",
    "coverage_scope": "`metadata.reading_contract.scope`",
    "reading_mode": "`metadata.reading_contract.reading_mode`",
    "chapter_disposition_status": "`chapter_disposition[].status`",
    "statement_type": "`core_arguments[].statement_type`",
    "verifiability": "`core_arguments[].verifiability`",
    "reader_status": "`metadata.reader_status`",
}


def build_block() -> str:
    schema = load_schema()
    lines = [
        BEGIN,
        "",
        "## 六、契约枚举与引用格式（自动生成）",
        "",
        "> 唯一来源是 `references/output-schema.json`。改枚举先改 JSON，再运行 "
        "`python -m funnelread tool run schema-doc`；`run_checks.py` 会用 `--check` 拦下不一致。",
        "",
        "| 字段 | 允许取值 |",
        "|---|---|",
    ]
    for name, title in ENUM_TITLES.items():
        values = "、".join(f"`{value}`" for value in schema["enums"][name])
        lines.append(f"| {title} | {values} |")

    lines += [
        "",
        "引用格式（正则同样来自 JSON 的 `patterns.source_ref`）：",
        "",
        "| 形式 | 含义 |",
        "|---|---|",
    ]
    for item in schema["ref_formats"]:
        lines.append(f"| `{item['form']}` | {item['meaning']} |")

    groups = "、".join(f"`{name}`" for name in schema["required_keys"])
    lines += [
        "",
        f"必填键分组（`required_keys`）：{groups}。分组内容以 JSON 为准，校验器逐组读取。",
        "",
        END,
    ]
    return "\n".join(lines)


def apply_block(text: str, block: str) -> str:
    if BEGIN in text and END in text:
        head, rest = text.split(BEGIN, 1)
        _, tail = rest.split(END, 1)
        return f"{head}{block}{tail}"
    return text.rstrip("\n") + "\n\n" + block + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="生成或校验 output-schema.md 的枚举段")
    parser.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = parser.parse_args()

    current = DOC_PATH.read_text(encoding="utf-8")
    updated = apply_block(current, build_block())

    if args.check:
        if current != updated:
            print("output-schema.md 与 output-schema.json 不一致：请运行 python -m funnelread tool run schema-doc", file=sys.stderr)
            return 1
        print("schema 文档与 JSON 一致")
        return 0

    if current != updated:
        DOC_PATH.write_text(updated, encoding="utf-8", newline="\n")
        print(f"已更新 {DOC_PATH}")
    else:
        print("无变化")
    return 0


if __name__ == "__main__":
    sys.exit(main())
