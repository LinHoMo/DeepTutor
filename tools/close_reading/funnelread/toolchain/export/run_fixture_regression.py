#!/usr/bin/env python3
"""End-to-end regression on synthetic paper/report/article/TXT fixtures.

每个夹具都按现役标准生产：schema 1.3 资产 + 章节处置 + report-v1 + vault，
并跑契约/引用/证据/阅读契约/投影一致性/vault 门禁，而不是只验 JSON 形状。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

FIXTURES = [
    ("paper.md", "S901", "paper"),
    ("report.md", "S902", "report"),
    ("long_article_gb18030.txt", "S903", "article"),
]


def sha256(path: Path) -> str:
    """唯一实现：lib.asset_metrics -> funnelread.core.store（大写、流式）。"""
    import sys
    for _parent in Path(__file__).resolve().parents:
        if (_parent / "lib" / "asset_metrics.py").is_file():
            if str(_parent) not in sys.path:
                sys.path.insert(0, str(_parent))
            break
    from lib.asset_metrics import sha256_file
    return sha256_file(path)

def chapter_texts(extract_dir: Path) -> Dict[str, str]:
    chapters: Dict[str, str] = {}
    for line in (extract_dir / "parents.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        chapters.setdefault(row["chapter_id"], "")
        chapters[row["chapter_id"]] += str(row.get("text") or "")
    return chapters


def minimal_asset(source_id: str, text_type: str, title: str, first_parent: Dict[str, Any], manifest_sha: str, chapters: Dict[str, str]) -> Dict[str, Any]:
    ref = first_parent["source_refs"][0]
    chapter_id = first_parent["chapter_id"]
    chapter_title = first_parent.get("chapter_title") or chapter_id
    quote = str(first_parent.get("text") or "").strip().replace("\n", " ")[:60]
    with_text = {cid for cid, text in chapters.items() if text.strip()}
    uncited = sorted(with_text - {chapter_id})
    return {
        "schema_version": "1.3",
        "mode": "single",
        "metadata": {
            "title": title + "：夹具校验",
            "source_ids": [source_id],
            "text_type": text_type,
            "extraction_status": "complete",
            "missing_information": ["合成夹具，不含真实数据；只验证链路。"],
            "reference_policy": "夹具引用来自第一次分块。",
            "asset_version": "v1",
            "reader_status": "selftest",
            "coverage_mode": "full",
            "reading_contract": {
                "scope": "full",
                "reading_mode": "fresh",
                "target_chapters": [],
                "target_themes": [],
                "chapter_disposition_file": "quality/chapter-disposition.json",
                "source_manifest_sha256": manifest_sha,
            },
            "citation_coverage": {
                "chapters_with_text": len(with_text),
                "chapters_cited": len(with_text & {chapter_id}),
                "cited_ratio": round(len(with_text & {chapter_id}) / len(with_text), 4) if with_text else 0.0,
                "uncited_chapters": uncited,
            },
        },
        "core_topic": {"question": "夹具是否走通解析与校验链路？", "conclusion": "能走通。", "source_refs": [ref]},
        "theme_tree": [
            {
                "theme": "链路回归",
                "summary": "合成夹具只验证解析、分块与校验链路。",
                "chapter_ids": [chapter_id],
                "argument_ids": [f"{source_id}-A01"],
                "source_refs": [ref],
            }
        ],
        "logic_framework": [{"step": 1, "title": "解析", "summary": "完成标准化分块。", "source_refs": [ref]}],
        "audience": {"target_readers": ["测试"], "problems_solved": ["链路回归"]},
        "core_arguments": [
            {
                "argument_id": f"{source_id}-A01",
                "argument": "合成夹具可产生可定位引用，并走通 1.3 契约与投影门禁。",
                "statement_type": "综合归纳",
                "basis_refs": [ref],
                "evidence": [{"claim": quote, "source_refs": [ref]}],
                "source_refs": [ref],
                "section_path": [title, chapter_title],
                "confidence": "中",
                "confidence_basis": "夹具只有一个论点、一条直接段落引用，不足以支撑高置信。",
                "evidence_type": "原文陈述",
                "counter_evidence": [],
                "display": {
                    "title": "夹具链路可走通",
                    "summary": "合成夹具验证解析、分块、1.3 契约与 report-v1/vault 投影链路。",
                    "key_points": ["引用来自真实分块锚点", "夹具结果不代表真实出版物效果"],
                    "aliases": [],
                    "tags": ["夹具"],
                },
            }
        ],
        "key_concepts": [{"term": "合成夹具", "definition": "构造的测试文本，不是真实出版物。", "source_refs": [ref]}],
        "action_guide": [
            {
                "step": 1,
                "action": "在真实场景中先运行解析质量检查。",
                "basis": "综合归纳",
                "prerequisites": ["有输入文件"],
                "notes": ["夹具结果不代表真实出版物效果。"],
                "source_refs": [ref],
            }
        ],
        "ai_usage": {
            "applicable_scenarios": ["链路回归"],
            "prerequisites": [],
            "reasoning_boundaries": ["不得把夹具数字当事实"],
            "complementary_contexts": [],
        },
        "application_boundary": {
            "assumptions": [],
            "applicable_contexts": ["测试"],
            "excluded_contexts": ["真实决策"],
            "source_refs": [],
        },
        "limitations": [{"issue": "合成夹具，不是真实文本。", "type": "信息缺失", "source_refs": []}],
        "interpretations": [],
    }


def write_disposition(extract_dir: Path, source_id: str, manifest_sha: str, chapters: Dict[str, str], cited: Dict[str, List[str]]) -> None:
    entries = []
    for chapter_id, text in sorted(chapters.items()):
        if not text.strip():
            entries.append({"chapter_id": chapter_id, "status": "empty", "reason": "无正文（标题章或空白章）。"})
        elif chapter_id in cited:
            entries.append({"chapter_id": chapter_id, "status": "read_cited", "cited_by": cited[chapter_id], "reason": "夹具论点直接引用本章段落。"})
        else:
            entries.append({"chapter_id": chapter_id, "status": "read_background", "reason": "合成夹具只生产一个论点，其余章节作为背景吸收，不支撑独立论点。"})
    payload = {"source_id": source_id, "source_manifest_sha256": manifest_sha, "chapters": entries}
    target = extract_dir / "quality" / "chapter-disposition.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def run_utf8(command: List[str]) -> subprocess.CompletedProcess:
    """子进程按 UTF-8 输出，父进程也必须显式按 UTF-8 解码（中文 Windows 默认 GBK）。"""
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def run_required(command: List[str], label: str) -> None:
    """必须成功的步骤：先打印已捕获的输出，再判退出码。

    不能用 check=True：CalledProcessError 会把捕获到的 stdout/stderr 吞在异常里，
    CI 日志上只看得到一个退出码，没法定位夹具是哪一步坏的。
    """
    proc = run_utf8(command)
    if proc.returncode != 0:
        output = ((proc.stdout or "") + (proc.stderr or "")).splitlines()
        print(f"{label} 失败（退出码 {proc.returncode}），子进程输出末 40 行：")
        for line in output[-40:]:
            print(f"  {line}")
        raise SystemExit(f"{label} 失败，夹具回归中止。")


def run_gate(scripts: Path, command: List[str]) -> Dict[str, Any]:
    proc = run_utf8([sys.executable] + command)
    return {"command": " ".join(command), "returncode": proc.returncode, "ok": proc.returncode == 0, "tail": ((proc.stdout or "") + (proc.stderr or "")).splitlines()[-3:]}


def build_case(scripts: Path, base: Path, extract_dir: Path, source_id: str, text_type: str, title: str) -> Dict[str, Any]:
    manifest_sha = sha256(extract_dir / "manifest.json")
    chapters = chapter_texts(extract_dir)
    first_parent = json.loads((extract_dir / "parents.jsonl").read_text(encoding="utf-8").splitlines()[0])
    asset = minimal_asset(source_id, text_type, title, first_parent, manifest_sha, chapters)
    cited = {first_parent["chapter_id"]: [f"{source_id}-A01"]}
    write_disposition(extract_dir, source_id, manifest_sha, chapters, cited)
    single = base / "single"
    single.mkdir(parents=True, exist_ok=True)
    asset_path = single / f"{title}.json"
    asset_path.write_text(json.dumps(asset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    gates = [
        run_gate(scripts, [str(scripts / "core" / "validate_output.py"), str(asset_path)]),
        run_gate(scripts, [str(scripts / "render_report.py"), "--asset", str(asset_path), "--out", str(single / f"{title}.md")]),
        run_gate(scripts, [str(scripts / "render_vault.py"), "--results-dir", str(base)]),
        run_gate(scripts, [str(scripts / "core" / "verify_refs.py"), "--results-dir", str(base), "--output", str(base / "quality" / "reference-integrity.json")]),
        run_gate(scripts, [str(scripts / "core" / "verify_evidence.py"), "--results-dir", str(base), "--output", str(base / "quality" / "evidence-relevance.json")]),
        run_gate(scripts, [str(scripts / "core" / "check_reading_contract.py"), "--results-dir", str(base), "--output", str(base / "quality" / "reading-contract.json")]),
        run_gate(scripts, [str(scripts / "core" / "check_report_consistency.py"), "--results-dir", str(base), "--output", str(base / "quality" / "report-consistency.json")]),
        run_gate(scripts, [str(scripts / "check_vault.py"), "--results-dir", str(base), "--output", str(base / "quality" / "vault-check.json")]),
    ]
    manifest = json.loads((extract_dir / "manifest.json").read_text(encoding="utf-8"))
    return {
        "fixture": title,
        "source_id": source_id,
        "text_type": text_type,
        "schema_version": "1.3",
        "chapters": manifest["statistics"]["chapter_count"],
        "parent_chunks": manifest["statistics"]["parent_chunk_count"],
        "parent_coverage_complete": json.loads((extract_dir / "quality.json").read_text(encoding="utf-8"))["parent_coverage_complete"],
        "encoding": manifest.get("details", {}).get("encoding"),
        "gates": gates,
        "pass": all(gate["ok"] for gate in gates),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root
    scripts = root / "funnelread" / "toolchain"
    fixture_dir = root / "tests/fixtures"
    out_root = fixture_dir / "out"
    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": "以下均为合成夹具，用于验证解析、分块与校验链路，不构成真实文体效果证明。",
        "cases": [],
    }
    for filename, source_id, text_type in FIXTURES:
        path = fixture_dir / filename
        base = out_root / path.stem
        extract_dir = base / "extracted" / path.stem
        run_required(
            [sys.executable, str(scripts / "core" / "prepare_book.py"), str(path), str(extract_dir), "--source-id", source_id, "--title", path.stem],
            f"prepare_book {path.name}",
        )
        report["cases"].append(build_case(scripts, base, extract_dir, source_id, text_type, path.stem))
    pdflatex = shutil.which("pdflatex")
    pdftotext = shutil.which("pdftotext")
    tex = fixture_dir / "text_pdf.tex"
    if pdflatex and pdftotext and tex.is_file():
        base = out_root / "text_pdf"
        base.mkdir(parents=True, exist_ok=True)
        pdf = base / "text_pdf.pdf"
        extracted = base / "extracted.md"
        run_required(
            [pdflatex, "-interaction=nonstopmode", "-halt-on-error", "-output-directory", str(base), str(tex)],
            "pdflatex text_pdf.tex",
        )
        run_required([pdftotext, "-layout", "-enc", "UTF-8", str(pdf), str(extracted)], "pdftotext text_pdf.pdf")
        extract_dir = base / "extracted" / "normalized"
        run_required(
            [sys.executable, str(scripts / "core" / "prepare_book.py"), str(extracted), str(extract_dir),
             "--source-id", "S904", "--title", "text_pdf"],
            "prepare_book text_pdf",
        )
        case = build_case(scripts, base, extract_dir, "S904", "paper", "text_pdf")
        case["fixture"] = "text_pdf.tex -> pdflatex -> pdftotext"
        case["encoding"] = "text-layer PDF (no OCR)"
        report["cases"].append(case)
    else:
        report["cases"].append(
            {
                "fixture": "text_pdf.tex",
                "skipped": True,
                "reason": "pdflatex 或 pdftotext 不可用；此夹具验证文字层 PDF 路径，需要本机安装两者。",
                "pass": True,
            }
        )

    report["pass"] = all(item["pass"] for item in report["cases"])
    output = fixture_dir / "out" / "regression-report.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for item in report["cases"]:
        failed = [gate["command"] for gate in item.get("gates", []) if not gate["ok"]]
        print(
            f"{item['fixture']}: pass={item['pass']} "
            f"chapters={item.get('chapters', '-')} encoding={item.get('encoding', '-')}"
            + (f" FAILED={failed}" if failed else "")
        )
    print(f"-> {output}")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())