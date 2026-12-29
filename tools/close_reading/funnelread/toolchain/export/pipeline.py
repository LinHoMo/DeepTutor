#!/usr/bin/env python3
"""Stage DAG for one book's extraction pipeline.

为什么需要这个脚本：在此之前，36 个脚本的执行顺序只写在 SKILL.md 的散文里，
漏一步、跑错顺序、拿旧产物继续跑，全靠人记。本脚本把流程固化成阶段声明：

    extract → frontmatter → clean → reflow → chunk → verify → report

每个阶段声明输入、输出与命令；跑完写 ``runs/<run_id>/manifest.json``（含每个产物的
sha256）。``--status`` 用哈希判断产物是否陈旧，``--resume`` 只补未完成的阶段。

安全约束：
- ``chunk`` 会重建 ``Sxxx#Cxxx-Pxxxx`` 编号，属于破坏性阶段；产物已存在时必须
  ``--force`` 才会重跑，否则跳过并说明原因。
- ``verify`` / ``report`` 只读，每次都跑。
- ``--dry-run`` 只打印命令与计划，不执行。

用法：
    python scripts/export/pipeline.py run  --book-dir project/investing/extracted/pdf-li-daxiao \
        --source-id S002 --results-dir project/investing --from verify --to report
    python scripts/export/pipeline.py run  ... --pdf project/.../S002.pdf --backend docling
    python scripts/export/pipeline.py status --book-dir project/investing/extracted/pdf-li-daxiao
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "funnelread" / "toolchain"

STAGE_ORDER = ["extract", "frontmatter", "clean", "reflow", "chunk", "verify", "report"]
DESTRUCTIVE = {"chunk"}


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

def rel(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


class Stage:
    def __init__(self, name: str, inputs: List[Path], outputs: List[Path], commands: List[List[str]]):
        self.name = name
        self.inputs = inputs
        self.outputs = outputs
        self.commands = commands


def build_stages(args: argparse.Namespace, book_dir: Path, results_dir: Path) -> List[Stage]:
    python = args.python
    source_id = args.source_id
    quality = results_dir / "quality"
    stages: List[Stage] = []

    if args.pdf:
        raw = book_dir / "content.raw.md"
        stages.append(
            Stage(
                "extract",
                [Path(args.pdf)],
                [raw, book_dir / "extract.json"],
                [[python, str(SCRIPTS / "ingest" / "extract_pdf_resumable.py"), str(args.pdf),
                  "--workdir", str(book_dir), "--output", str(raw), "--report", str(book_dir / "extract.json"),
                  "--backend", args.backend]],
            )
        )

    if args.frontmatter_pages:
        frontmatter = book_dir / "content.frontmatter.md"
        rules = book_dir / "frontmatter-rules.json"
        stages.append(
            Stage(
                "frontmatter",
                [book_dir / "content.raw.md"],
                [frontmatter],
                [[python, str(SCRIPTS / "ingest" / "split_frontmatter.py"), "--raw", str(book_dir / "content.raw.md"),
                  "--pages", args.frontmatter_pages, "--output", str(frontmatter),
                  "--rules", str(rules), "--report", str(quality / "frontmatter-rebuild.json")],
                 [python, str(SCRIPTS / "ingest" / "check_frontmatter.py"), "--results-dir", str(results_dir)]],
            )
        )

    if args.body_start_page:
        cleaned = book_dir / "content.cleaned.md"
        stages.append(
            Stage(
                "clean",
                [book_dir / "content.raw.md"],
                [cleaned],
                [[python, str(SCRIPTS / "ingest" / "clean_ocr_markdown.py"), str(book_dir / "content.raw.md"),
                  str(cleaned), "--body-start-page", str(args.body_start_page)]],
            )
        )

    if args.reflow:
        source = book_dir / (args.reflow_input or "content.cleaned.md")
        target = book_dir / "content.structured.md"
        stages.append(
            Stage(
                "reflow",
                [source],
                [target],
                [[python, str(SCRIPTS / "ingest" / "reflow_wrapped_text.py"), str(source), str(target)]],
            )
        )

    chunk_input = book_dir / "content.structured.md"
    chunk_cmd = [python, str(SCRIPTS / "core" / "prepare_book.py"), str(chunk_input), str(book_dir),
                 "--source-id", source_id]
    if args.title:
        chunk_cmd += ["--title", args.title]
    if args.origin:
        chunk_cmd += ["--origin", args.origin]
    if args.source_path:
        chunk_cmd += ["--source-path", args.source_path]
    if args.source_pages:
        chunk_cmd += ["--source-pages", str(args.source_pages)]
    if (book_dir / "extract.json").is_file():
        chunk_cmd += ["--extraction-report", str(book_dir / "extract.json")]
    # P4-1：prepare_book 实际写 5 个产物；陈旧检测必须覆盖全部，否则改了 content/children 不判 stale。
    stages.append(
        Stage(
            "chunk",
            [chunk_input],
            [
                book_dir / "parents.jsonl",
                book_dir / "children.jsonl",
                book_dir / "content.md",
                book_dir / "manifest.json",
                book_dir / "quality.json",
            ],
            [chunk_cmd],
        )
    )

    stages.append(
        Stage(
            "verify",
            [book_dir / "parents.jsonl"],
            [quality / "reference-integrity.json", quality / "evidence-relevance.json"],
            [[python, str(SCRIPTS / "core" / "verify_refs.py"), "--results-dir", str(results_dir),
              "--output", str(quality / "reference-integrity.json")],
             [python, str(SCRIPTS / "core" / "verify_evidence.py"), "--results-dir", str(results_dir),
              "--output", str(quality / "evidence-relevance.json")]],
        )
    )
    stages.append(
        Stage(
            "report",
            [quality / "evidence-relevance.json"],
            [quality / "checks-summary.json"],
            [[python, str(SCRIPTS / "export" / "run_checks.py"), "--results-dir", str(results_dir)]],
        )
    )
    return stages


def select(stages: List[Stage], start: Optional[str], stop: Optional[str]) -> List[Stage]:
    names = [stage.name for stage in stages]
    lo = names.index(start) if start in names else 0
    hi = names.index(stop) if stop in names else len(names) - 1
    if hi < lo:
        raise SystemExit(f"--to {stop} 在 --from {start} 之前，选不出任何阶段；请检查阶段顺序：{' -> '.join(names)}")
    return [stage for stage in stages[lo : hi + 1]]


def skip_reason(
    stage: Stage,
    args: argparse.Namespace,
    record: Optional[Dict[str, Any]],
    inputs_sha: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    if stage.name == "report":
        return None
    if stage.name == "verify":
        return None
    missing = [path for path in stage.inputs if not path.is_file()]
    if missing:
        return f"缺输入：{', '.join(p.name for p in missing)}"
    outputs_exist = all(path.is_file() for path in stage.outputs)
    if not outputs_exist:
        return None
    if stage.name in DESTRUCTIVE and not args.force:
        return "产物已存在，重建会改变引用编号；确认要重跑请加 --force"
    if record and not args.force:
        recorded = record.get("outputs_sha") or {}
        same = all(str(recorded.get(rel(path, args.book_dir)) or "").upper() == sha256(path).upper()
               for path in stage.outputs if path.is_file())
        # 产物没变不代表输入没变：上游换了书或换了参数时必须重跑。
        recorded_inputs = record.get("inputs_sha")
        inputs_same = inputs_sha is not None and recorded_inputs == inputs_sha
        if same and inputs_same:
            return "产物与输入哈希都与上次一致，跳过（--force 可强制）"
    return None


def run_commands(commands: List[List[str]]) -> Dict[str, Any]:
    logs = []
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    for command in commands:
        result = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        output = (result.stdout or "") + (result.stderr or "")
        tail = output.strip().splitlines()[-8:]
        logs.append({"command": " ".join(command), "returncode": result.returncode, "tail": tail})
        if result.returncode != 0:
            break
    failed = any(item["returncode"] != 0 for item in logs)
    return {"commands": logs, "ok": not failed}


def load_latest(book_dir: Path) -> Optional[Dict[str, Any]]:
    latest = book_dir / "runs" / "latest.json"
    if latest.is_file():
        return json.loads(latest.read_text(encoding="utf-8"))
    return None


def stage_record(manifest: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    for stage in manifest.get("stages", []):
        if stage.get("stage") == name:
            return stage
    return None


def augment_stage(stage: Stage, book_dir: Path) -> None:
    """阶段命令在构建时还看不到本阶段产物，运行前补上后置依赖。

    ``extract`` 会新写 ``extract.json``；``chunk`` 的命令在构建时看不到它，
    所以 --extraction-report 只能在运行前追加，否则 manifest 永远缺
    extraction.backend，结构门禁直接失败。
    """
    if stage.name != "chunk":
        return
    report = book_dir / "extract.json"
    command = stage.commands[0]
    if report.is_file() and "--extraction-report" not in command:
        command.extend(["--extraction-report", str(report)])
        stage.inputs.append(report)


def cmd_run(args: argparse.Namespace) -> int:
    book_dir: Path = args.book_dir
    results_dir: Path = args.results_dir
    if not book_dir.is_dir():
        raise SystemExit(f"book-dir 不存在：{book_dir}")

    stages = select(build_stages(args, book_dir, results_dir), args.start, args.stop)
    latest = load_latest(book_dir) if args.resume else None
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest: Dict[str, Any] = {
        "run_id": run_id,
        "book_dir": str(book_dir),
        "results_dir": str(results_dir),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "stages": [],
    }

    exit_code = 0
    for stage in stages:
        augment_stage(stage, book_dir)
        record = stage_record(latest, stage.name) if latest else None
        inputs_sha = {rel(path, book_dir): sha256(path) for path in stage.inputs if path.is_file()}
        reason = skip_reason(stage, args, record, inputs_sha)
        if args.dry_run:
            print(f"[dry-run] {stage.name}: " + ("跳过（" + reason + "）" if reason else "执行 " + " && ".join(" ".join(c) for c in stage.commands)))
            manifest["stages"].append({"stage": stage.name, "status": "planned" if not reason else "skipped", "reason": reason, "inputs_sha": inputs_sha})
            continue
        if reason:
            print(f"skip {stage.name}: {reason}")
            manifest["stages"].append(
                {
                    "stage": stage.name,
                    "status": "skipped",
                    "reason": reason,
                    "inputs_sha": inputs_sha,
                    "outputs_sha": {rel(path, book_dir): sha256(path) for path in stage.outputs if path.is_file()},
                }
            )
            continue

        started = datetime.now(timezone.utc).isoformat()
        outcome = run_commands(stage.commands)
        outputs_sha = {rel(path, book_dir): sha256(path) for path in stage.outputs if path.is_file()}
        status = "ok" if outcome["ok"] else "failed"
        manifest["stages"].append(
            {
                "stage": stage.name,
                "status": status,
                "started_at": started,
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "inputs_sha": inputs_sha,
                "outputs_sha": outputs_sha,
                "commands": outcome["commands"],
            }
        )
        print(f"{status} {stage.name}")
        if not outcome["ok"]:
            exit_code = 1
            for item in outcome["commands"]:
                if item["returncode"] != 0:
                    print(f"  $ {item['command']}")
                    for line in item["tail"]:
                        print(f"  {line}")
            break

    manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
    manifest["summary"] = {
        "total": len(manifest["stages"]),
        "ok": sum(1 for item in manifest["stages"] if item["status"] == "ok"),
        "skipped": sum(1 for item in manifest["stages"] if item["status"] == "skipped"),
        "failed": sum(1 for item in manifest["stages"] if item["status"] == "failed"),
    }
    if args.dry_run:
        print(f"dry-run 完成，未写入 manifest（{manifest['summary']}）")
        return 0
    runs = book_dir / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    out = runs / f"{run_id}.json"
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    out.write_text(text, encoding="utf-8", newline="\n")
    (runs / "latest.json").write_text(text, encoding="utf-8", newline="\n")
    print(f"manifest -> {out} ({manifest['summary']})")
    return exit_code


def cmd_status(args: argparse.Namespace) -> int:
    book_dir: Path = args.book_dir
    manifest = load_latest(book_dir)
    if not manifest:
        print(f"没有 run manifest：{book_dir / 'runs' / 'latest.json'}")
        return 2
    rows = []
    for item in manifest.get("stages", []):
        stage = item.get("stage")
        current = {}
        stale = []
        for path_str, recorded in (item.get("outputs_sha") or {}).items():
            path = book_dir / path_str
            if not path.is_file():
                stale.append(f"{path_str} 缺失")
                continue
            current[path_str] = sha256(path)
            if current[path_str] != recorded:
                stale.append(f"{path_str} 已变更")
        if item.get("status") == "skipped":
            rows.append(
                {
                    "stage": stage,
                    "status": "stale" if stale else "skipped",
                    "reason": item.get("reason"),
                    "detail": stale,
                }
            )
            continue
        rows.append({"stage": stage, "status": "stale" if stale else "fresh", "detail": stale})
    result = {"run_id": manifest.get("run_id"), "summary": manifest.get("summary"), "stages": rows}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(target: argparse.ArgumentParser) -> None:
        target.add_argument("--book-dir", type=Path, required=True)
        target.add_argument("--results-dir", type=Path, default=None)
        target.add_argument("--source-id", default=None)
        target.add_argument("--python", default=sys.executable)

    run_parser = sub.add_parser("run", help="执行阶段 DAG")
    add_common(run_parser)
    run_parser.add_argument("--pdf", default=None)
    run_parser.add_argument("--backend", default="docling")
    run_parser.add_argument("--frontmatter-pages", default=None)
    run_parser.add_argument("--body-start-page", type=int, default=None)
    run_parser.add_argument("--reflow", action="store_true")
    run_parser.add_argument("--reflow-input", default=None)
    run_parser.add_argument("--title", default=None)
    run_parser.add_argument("--origin", default=None)
    run_parser.add_argument("--source-path", default=None)
    run_parser.add_argument("--source-pages", type=int, default=None)
    run_parser.add_argument("--from", dest="start", default=None, choices=STAGE_ORDER)
    run_parser.add_argument("--to", dest="stop", default=None, choices=STAGE_ORDER)
    run_parser.add_argument("--force", action="store_true")
    run_parser.add_argument("--resume", action="store_true")
    run_parser.add_argument("--dry-run", action="store_true")

    status_parser = sub.add_parser("status", help="检查产物是否陈旧")
    add_common(status_parser)

    args = parser.parse_args()
    if not args.results_dir:
        args.results_dir = args.book_dir.parent.parent
    args.book_dir = args.book_dir.resolve()
    args.results_dir = args.results_dir.resolve()
    if args.command == "status":
        return cmd_status(args)
    if not args.source_id:
        manifest_path = args.book_dir / "manifest.json"
        if manifest_path.is_file():
            args.source_id = json.loads(manifest_path.read_text(encoding="utf-8")).get("source_id")
    if not args.source_id and (not args.start or STAGE_ORDER.index(args.start) <= STAGE_ORDER.index("chunk")):
        raise SystemExit("缺少 --source-id（目录名不足以推断来源编号）")
    return cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
