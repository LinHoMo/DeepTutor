"""FunnelRead CLI —— 内核之上的薄客户端。

所有逻辑都在库里；本文件只做参数解析与结果打印。默认路径：

    funnelread init <dir> --title 书名
    funnelread ingest <dir> <book.pdf|md> --source-id S001
    funnelread run <dir> --source-id S001            # 读+合并+装配+门禁+发布
    funnelread project <dir> --source-id S001        # report + vault + pack 投影
    funnelread status <dir>

换执行体：`--reader human --worksheet <file>` 用人类批注；`--reader agent`
需要注入 runner（在 Python 中构造 `AgentReader(runner)`）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from funnelread.engine.session import ReadingSession
from funnelread.projects.personal import create_project, load_project
from funnelread.readers import AgentReader, DeterministicReader, HumanReader


def _reader(name: str, worksheet: Optional[str], project=None):
    """解析阅读执行体。

    ``--runner module:function`` 或 ``builtin:cli_llm|manual|deterministic``
    走统一解析；``--reader human`` 用批注工作表。
    """
    if name == "human":
        return HumanReader(worksheet)
    from funnelread.runners import RunnerError, resolve_runner

    try:
        return resolve_runner(
            name,
            project_config=project.manifest.to_dict() if project else None,
            workdir=project.root if project else None,
        )
    except RunnerError as exc:
        raise SystemExit(str(exc)) from exc


def cmd_init(args) -> int:
    proj = create_project(args.dir, args.title, scope=args.scope)
    print(json.dumps(proj.status_report(), ensure_ascii=False, indent=2))
    return 0


def cmd_ingest(args) -> int:
    from funnelread.ingest_bridge import ingest

    proj = load_project(args.dir)
    result = ingest(proj, args.source_id, args.book, title=args.title,
                    backend=args.backend, pages=args.pages)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_run(args) -> int:
    proj = load_project(args.dir)
    from funnelread.engine.progress import Progress, console_listener

    session = ReadingSession(proj, _reader(args.reader, args.worksheet, proj), args.source_id)
    tracker = Progress(source_id=args.source_id)
    if not args.quiet:
        tracker.subscribe(console_listener(quiet=args.quiet))
    session.read(only_chapters=args.only_chapters or None, progress=tracker,
                 skip_front_matter=not args.include_front_matter)
    if not args.quiet and tracker.total_chapters:
        summary = tracker.summary()
        print(f"\n阅读完成：{summary['chapters_completed']}/{summary['chapters_total']} 章 · "
              f"{summary['claims']} 条 claim · {summary['elapsed_seconds']}s"
              + (f" · {summary['failed']} 章失败" if summary["failed"] else ""))
    asset = session.assemble(session.merge(), reader_status=args.reader_status)
    reports = session.gate(args.profile)
    if session.draft_path:
        print(f"旧项目重读草稿已保存到 {session.draft_path}，请对照 single 原资产复核。")
    ok = all(r.ok for r in reports)
    for report in reports:
        mark = "ok" if report.ok else "FAIL"
        print(f"[{mark}] {report.name}" + (f" {report.violations[:2]}" if not report.ok else ""))
    if not ok and not args.force:
        print("门禁未通过，不发布。修复后重跑，或 --force 仅装配不发布。")
        return 1
    if not args.no_release and not session.draft_path:
        release = session.release()
        print(f"release={release['version']} arguments={len(asset['core_arguments'])}")
    return 0


def cmd_project(args) -> int:
    from funnelread.projections import render_html, render_pack, render_report_v1, render_vault

    proj = load_project(args.dir)
    wanted = args.only or ["report", "html", "vault", "pack"]
    results = {}
    if "report" in wanted:
        results["report"] = render_report_v1(proj, args.source_id)
    if "html" in wanted:
        results["html"] = render_html(proj, args.source_id)
    if "vault" in wanted:
        results["vault"] = render_vault(proj, args.source_id)
    if "pack" in wanted:
        results["pack"] = render_pack(proj, args.source_id)
    if "overview" in wanted:
        from funnelread.reports.completion import write_vault_overview

        path = write_vault_overview(proj)
        results["overview"] = {"path": str(path), "files": 1}
    for name, result in results.items():
        detail = result.get("skipped") or f"files={result.get('files', 1)}"
        print(f"[ok] {name}: {detail}")
    return 0


def cmd_ask(args) -> int:
    """读者验证：只凭资产回答，问题不清就先澄清。"""
    from funnelread.engine.clarify import ask
    from funnelread.readers import AgentReader

    proj = load_project(args.dir)
    asset_path = proj.asset_path(args.source_id)
    if not asset_path.exists():
        print(f"资产不存在：{asset_path}")
        return 1
    asset_text = asset_path.read_text(encoding="utf-8")
    try:
        reader = _reader(args.reader, None, proj)
    except SystemExit:
        reader = None
    if reader is None or not hasattr(reader, "answer_question"):
        print("当前执行体不支持回答；用 --reader builtin:cli_llm 或 module:function")
        return 1
    try:
        outcome = ask(reader, args.question, asset_text)
    except NotImplementedError:
        print("当前执行体不支持回答；请使用 builtin:deterministic 或提供问答执行体。")
        return 1
    data = outcome.to_dict()
    print(json.dumps(data, ensure_ascii=False, indent=2))
    if not outcome.usable:
        print("\n这个问题无法用于验证（需要澄清）。澄清后再问，或换一个可判定的问题。")
        return 2
    if outcome.can_answer_from_toc:
        print("\n注意：该答案可仅凭目录得出，不构成『读懂』的证明。")
    return 0


def cmd_lint(args) -> int:
    """提交前自查：引用语法、空字段、重复 ID、OCR 残留。"""
    from funnelread.core.refs import AnchorIndex
    from funnelread.engine.lint import lint_file

    proj = load_project(args.dir)
    asset_path = proj.asset_path(args.source_id)
    if not asset_path.exists():
        print(f"资产不存在：{asset_path}")
        return 1
    anchors = None
    if not args.no_anchors:
        try:
            index = AnchorIndex.from_extract_dir(proj.extracted_dir(args.source_id))
            anchors = set(index.paragraphs) | set(index.pages)
        except (OSError, FileNotFoundError):
            print("（提取层不可用，跳过锚点存在性检查）")
    report = lint_file(asset_path, anchors=anchors)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        stats = report.stats
        print(f"{Path(report.asset_path).name} · {stats.get('mode')} · {stats.get('arguments')} 论点")
        for issue in report.errors():
            line = f"[error] {issue.where}: {issue.message}"
            if issue.fix:
                line += f"\n        修法：{issue.fix}"
            print(line)
        for issue in report.warnings():
            line = f"[warn ] {issue.where}: {issue.message}"
            if issue.fix:
                line += f"\n        修法：{issue.fix}"
            print(line)
        if report.ok and not report.warnings():
            print("[ok] lint 通过，无问题。")
        elif report.ok:
            print(f"[ok] 无错误，{len(report.warnings())} 条警告。")
        else:
            print(f"lint 未通过：{len(report.errors())} 个错误。修复后重跑 gate。")
    return 0 if report.ok else 1


def cmd_audit_evidence(args) -> int:
    """三态证据处置：verify / re-attribute / flag。"""
    from funnelread.core.refs import AnchorIndex
    from funnelread.engine.attribution import audit_asset

    proj = load_project(args.dir)
    asset_path = proj.asset_path(args.source_id)
    if not asset_path.exists():
        print(f"资产不存在：{asset_path}")
        return 1
    asset = json.loads(asset_path.read_text(encoding="utf-8"))
    anchors = AnchorIndex.from_extract_dir(proj.extracted_dir(args.source_id))
    result = audit_asset(asset, anchors)
    counts = result.counts()
    print(f"证据 {len(result.dispositions)} 条 · 确认 {counts['verified']} · "
          f"改指 {counts['re_attributed']} · 待核 {counts['flagged']}")
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    for item in result.flagged():
        print(f"[FLAG] {item.argument_id}: {item.claim[:70]}")
        print(f"       {item.reason}")
    for item in result.dispositions:
        if item.state == "re_attributed":
            print(f"[RE-ATTR] {item.argument_id}: {item.original_refs} → {item.new_refs}")
    if not result.ok:
        print("有待核条目：这些 claim 在书里找不到支持，必须人工确认后才能发布。")
        return 1
    return 0


def cmd_audit_multi(args) -> int:
    """核查多书整合有没有新增主张（多文档幻觉高危区）。"""
    from funnelread.engine.multi_audit import check_project

    proj = load_project(args.dir)
    try:
        report = check_project(proj, args.name or "")
    except FileNotFoundError as exc:
        print(f"核查失败：{exc}")
        return 1
    counts = report.counts()
    print(f"论点 {len(report.verdicts)} 条 · 逐字 {counts['verbatim']} · "
          f"拼接 {counts['derived']} · 编造 {counts['fabricated']}")
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    for verdict in report.fabricated():
        print(f"[FAIL] {verdict.argument_id}: {verdict.text[:70]}")
    if not report.ok:
        print("多书整合存在无出处的论点，必须删除或改回单书原句。")
        return 1
    print("[ok] 所有论点都能回到单书，未发现新增主张。")
    return 0


def cmd_estimate(args) -> int:
    """跑之前看预算：token / 耗时 / 费用。"""
    from funnelread.engine.estimate import estimate_read, load_calibration

    proj = load_project(args.dir)
    config = ((proj.manifest.reader or {}).get("cli_llm") or {})
    model = args.model or config.get("model", "")
    estimate = estimate_read(
        proj, args.source_id, model=model, family=args.family,
        only_chapters=args.only_chapters or None,
        calibration=load_calibration(proj),
    )
    if args.json:
        print(json.dumps(estimate.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"{proj.manifest.title} · {args.source_id}")
        print(estimate.render())
    return 0


def cmd_revise(args) -> int:
    from funnelread.engine.revise import ReviseError, apply_patch

    proj = load_project(args.dir)
    session = ReadingSession(proj, _reader(args.reader, None, proj), args.source_id)
    try:
        result = apply_patch(proj, args.source_id, args.patch, session=session,
                             profile=args.profile, release=args.release)
    except ReviseError as exc:
        print(f"修订失败：{exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_merge_books(args) -> int:
    """由多个单书资产生成多书整合骨架。"""
    from funnelread.engine.multi import MergeError, build_multi

    proj = load_project(args.dir)
    assets = {}
    for sid in args.sources:
        path = proj.asset_path(sid)
        if not path.exists():
            print(f"缺少资产：{sid}（{path}）")
            return 1
        assets[sid] = json.loads(path.read_text(encoding="utf-8"))
    try:
        merged = build_multi(assets, title=args.title or proj.manifest.title,
                             category=args.category)
    except MergeError as exc:
        print(f"整合失败：{exc}")
        return 1
    out = proj.path("asset", f"multi-{'-'.join(args.sources)}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "path": str(out),
        "documents": len(merged["documents"]),
        "consensus": len(merged["consensus_lib"]),
        "divergence": len(merged["divergence_list"]),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_gate(args) -> int:
    proj = load_project(args.dir)
    session = ReadingSession(proj, DeterministicReader(), args.source_id)
    reports = session.gate(args.profile)
    for report in reports:
        print(f"[{'ok' if report.ok else 'FAIL'}] {report.name}")
        for violation in report.violations:
            print(f"    {violation}")
    return 0 if all(r.ok for r in reports) else 1


def cmd_status(args) -> int:
    proj = load_project(args.dir)
    if args.detailed:
        from funnelread.reports import build_report, render_text

        report = build_report(proj)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(render_text(report))
        return 0
    print(json.dumps(proj.status_report(), ensure_ascii=False, indent=2))
    return 0


def cmd_adopt(args) -> int:
    from funnelread.projects.migrate import adopt_category

    report = adopt_category(args.dir, title=args.title, scope=args.scope,
                            tags=args.tags, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_tool(args) -> int:
    """toolchain 统一入口：list 或 run <name>。"""
    from funnelread.toolchain_entry import list_tools, run_tool

    if args.tool_action == "list" or not args.tool_name:
        return list_tools()
    return run_tool(args.tool_name, args.tool_args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="funnelread", description="漏斗精读 2.0")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="创建个人项目")
    p.add_argument("dir")
    p.add_argument("--title", required=True)
    p.add_argument("--scope", default="full", choices=["full", "thematic"])
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("ingest", help="摄取：PDF/EPUB/HTML/纯文本 → 提取层")
    p.add_argument("dir")
    p.add_argument("book")
    p.add_argument("--source-id", required=True)
    p.add_argument("--title", default="")
    p.add_argument("--backend", default="auto", choices=["auto", "text", "ocr", "docling", "vision"])
    p.add_argument("--pages", default=None)
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("run", help="阅读+合并+装配+门禁+发布")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--reader", default="builtin:deterministic",
                   help="执行体：builtin:deterministic|cli_llm|manual、module:function 或 human")
    p.add_argument("--worksheet", default=None, help="human 执行体的批注工作表")
    p.add_argument("--only-chapters", nargs="*", default=None,
                   help="只重读指定章节（增量维护大书）")
    p.add_argument("--reader-status", default="not_tested")
    p.add_argument("--profile", default="standard", choices=["core", "standard", "audit"])
    p.add_argument("--no-release", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--quiet", action="store_true", help="不显示进度")
    p.add_argument("--include-front-matter", action="store_true",
                   help="也精读前言类章节（版权页/序/目录等，默认跳过）")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("project", help="投影：report / vault / pack")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--only", nargs="*", choices=["report", "html", "vault", "pack", "overview"],
                   default=None)
    p.set_defaults(func=cmd_project)

    p = sub.add_parser("ask", help="读者验证：只凭资产回答（问题不清先澄清）")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--question", required=True)
    p.add_argument("--reader", default="builtin:deterministic")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("lint", help="提交前自查：引用语法/空字段/重复 ID/OCR 残留")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--no-anchors", action="store_true", help="跳过锚点存在性检查")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("audit-evidence", help="三态证据处置：确认/改指/待核")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_audit_evidence)

    p = sub.add_parser("audit-multi", help="核查多书整合有没有新增主张")
    p.add_argument("dir")
    p.add_argument("--name", default=None, help="指定 multi 资产名（默认取最新）")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_audit_multi)

    p = sub.add_parser("estimate", help="阅读前预估 token / 耗时 / 费用")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--model", default=None, help="模型名（用于推断族）")
    p.add_argument("--family", default=None, choices=list(__import__("funnelread.engine.estimate", fromlist=["MODEL_FAMILIES"]).MODEL_FAMILIES))
    p.add_argument("--only-chapters", nargs="*", default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_estimate)

    p = sub.add_parser("merge-books", help="多书整合：由单书资产生成 multi 骨架")
    p.add_argument("dir")
    p.add_argument("--sources", nargs="+", required=True, help="来源 ID，至少两个")
    p.add_argument("--title", default=None)
    p.add_argument("--category", default="reading")
    p.set_defaults(func=cmd_merge_books)

    p = sub.add_parser("revise", help="补丁修订：应用→门禁→（可选）发布")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--patch", required=True, help="补丁 JSON 路径")
    p.add_argument("--reader", default="builtin:deterministic")
    p.add_argument("--profile", default="standard", choices=["core", "standard", "audit"])
    p.add_argument("--release", action="store_true", help="门禁通过后发版")
    p.set_defaults(func=cmd_revise)

    p = sub.add_parser("gate", help="只跑门禁")
    p.add_argument("dir")
    p.add_argument("--source-id", required=True)
    p.add_argument("--profile", default="standard", choices=["core", "standard", "audit"])
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("status", help="项目体检")
    p.add_argument("dir")
    p.add_argument("--detailed", action="store_true", help="一页纸完成度报告")
    p.add_argument("--json", action="store_true", help="配合 --detailed 输出 JSON")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("tool", help="toolchain 统一入口（摄取/校验/投影/治理工具）")
    p.add_argument("tool_action", nargs="?", default="list", choices=["list", "run"])
    p.add_argument("tool_name", nargs="?", default=None)
    p.add_argument("tool_args", nargs=argparse.REMAINDER)
    p.set_defaults(func=cmd_tool)

    p = sub.add_parser("adopt", help="把 0.x 类别目录收编为个人项目（零字节改动）")
    p.add_argument("dir")
    p.add_argument("--title", default=None)
    p.add_argument("--scope", default="full", choices=["full", "thematic"])
    p.add_argument("--tags", nargs="*", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_adopt)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
