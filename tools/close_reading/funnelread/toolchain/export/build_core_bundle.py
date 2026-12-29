#!/usr/bin/env python3
"""Build a core-only FunnelRead bundle from core-package.json (no ingest/export)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "core-package.json"


def expand(patterns: list[str]) -> list[Path]:
    files: list[Path] = []
    for pattern in patterns:
        matches = sorted(ROOT.glob(pattern))
        if not matches:
            raise SystemExit(f"core-package.json 的 include 未匹配到文件：{pattern}")
        for path in matches:
            if path.is_file():
                files.append(path)
            elif path.is_dir():
                files.extend(sorted(item for item in path.rglob("*") if item.is_file()))
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "funnelread-core.zip")
    args = parser.parse_args()

    package = json.loads(MANIFEST.read_text(encoding="utf-8"))
    files = expand(package["include"])
    unique = sorted({path.resolve() for path in files})
    missing = [str(path.relative_to(ROOT)) for path in unique if not path.is_file()]
    if missing:
        raise SystemExit("打包文件缺失：" + ", ".join(missing))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in unique:
            archive.write(path, path.relative_to(ROOT).as_posix())
        metadata = {
            "name": package["name"],
            "description": package["description"],
            "built_at": datetime.now(timezone.utc).isoformat(),
            "file_count": len(unique),
            "files": [path.relative_to(ROOT).as_posix() for path in unique],
        }
        archive.writestr("CORE-PACKAGE.json", json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")

    digest = hashlib.sha256(args.output.read_bytes()).hexdigest().upper()
    print(f"core bundle={args.output} files={len(unique)} sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
