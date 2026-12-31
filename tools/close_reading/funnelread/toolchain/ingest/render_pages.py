#!/usr/bin/env python3
"""Render selected PDF pages to PNG for independent visual cross-checking."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import List


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--pages", required=True, help="逗号分隔的 PDF 物理页码，如 5,24,54")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--prefix", default="page")
    args = parser.parse_args()

    pdftoppm = shutil.which("pdftoppm")
    if not pdftoppm:
        raise SystemExit("未找到 pdftoppm；请先安装 Poppler，或用运行环境中的 PDF 工具导出原页图像。")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pages: List[int] = []
    for value in args.pages.split(","):
        value = value.strip()
        if value:
            if not value.isdigit() or int(value) < 1:
                raise SystemExit(f"无效页码：{value}")
            pages.append(int(value))

    rendered = []
    for page in pages:
        target = args.output_dir / f"{args.prefix}-{page:04d}"
        try:
            proc = subprocess.run(
                [pdftoppm, "-f", str(page), "-l", str(page), "-r", str(args.dpi), "-png", "-singlefile", str(args.pdf), str(target)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SystemExit(f"pdftoppm 无法执行（page {page}）：{exc}") from exc
        if proc.returncode != 0:
            raise SystemExit(
                f"pdftoppm 渲染失败（page {page}，退出码 {proc.returncode}）：{(proc.stderr or '').strip()[:300]}"
            )
        image = target.with_suffix(".png")
        if not image.is_file():
            raise SystemExit(f"渲染失败：page {page}")
        rendered.append({"page": page, "file": image.name, "dpi": args.dpi})

    manifest = args.output_dir / "render-manifest.json"
    merged: dict[int, dict] = {}
    if manifest.is_file():
        try:
            previous = json.loads(manifest.read_text(encoding="utf-8"))
            for item in previous.get("pages", []):
                if isinstance(item.get("page"), int):
                    merged[item["page"]] = item
        except (ValueError, OSError):
            pass
    for item in rendered:
        merged[item["page"]] = item
    pages_manifest = [merged[page] for page in sorted(merged)]
    manifest.write_text(json.dumps({"pdf": args.pdf.name, "pages": pages_manifest}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for item in rendered:
        print(f"page {item['page']} -> {item['file']}")
    print(f"-> {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
