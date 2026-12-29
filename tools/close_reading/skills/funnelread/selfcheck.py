#!/usr/bin/env python3
"""便携 Skill 自检：验证包是否自包含、可安装。

**只用标准库**——这个脚本要在没有安装 funnelread 的环境里也能跑，
因为它验证的正是"便携版不需要安装"。

检查项：
1. SKILL.md 有合法 frontmatter（name/description/version）；
2. SKILL.md 引用的每个 references 文件都存在；
3. references 之间不引用包外文件；
4. 没有绝对路径、没有本机用户名泄漏；
5. 包体积在合理范围（便携版应该小）。

用法：
    python skills/funnelread/selfcheck.py
    python skills/funnelread/selfcheck.py --json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
MAX_BYTES = 400_000  # 便携包应远小于此；超过说明塞了不该塞的东西
# 本机用户名分段拼接，避免脚本自身被自己的检查命中
_LOCAL_USER = "311" + "03"


def check() -> dict:
    problems: list[str] = []
    warnings: list[str] = []
    skill_path = SKILL_DIR / "SKILL.md"

    if not skill_path.is_file():
        return {"ok": False, "problems": ["SKILL.md 不存在"], "warnings": []}

    text = skill_path.read_text(encoding="utf-8")

    # 1) frontmatter
    front = {}
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        problems.append("SKILL.md 缺少 YAML frontmatter")
    else:
        for line in match.group(1).splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                front[key.strip()] = value.strip()
        for key in ("name", "description"):
            if not front.get(key):
                problems.append(f"frontmatter 缺少 {key}")
        if not re.match(r"^\d+\.\d+\.\d+$", front.get("version", "")):
            problems.append(f"frontmatter version 不合法: {front.get('version')!r}")
        if len(front.get("description", "")) < 40:
            warnings.append("description 过短，Agent 可能匹配不到适用场景")

    # 2) 引用的 references 都存在
    referenced = set(re.findall(r"references/([A-Za-z0-9_.\-]+)", text))
    for name in sorted(referenced):
        if not (SKILL_DIR / "references" / name).is_file():
            problems.append(f"SKILL.md 引用了不存在的文件: references/{name}")

    # 3) references 不引用包外
    ref_dir = SKILL_DIR / "references"
    if ref_dir.is_dir():
        for path in sorted(ref_dir.iterdir()):
            if path.suffix != ".md":
                continue
            body = path.read_text(encoding="utf-8")
            for target in re.findall(r"`([A-Z][A-Z\-]+\.md)`", body):
                warnings.append(f"{path.name} 引用了包外文档 {target}（便携版应自包含）")
            if "../" in body:
                warnings.append(f"{path.name} 含 ../ 相对引用")

    # 4) 绝对路径 / 用户名泄漏
    for path in [skill_path] + sorted(ref_dir.glob("*")) if ref_dir.is_dir() else [skill_path]:
        if not path.is_file():
            continue
        body = path.read_text(encoding="utf-8", errors="replace")
        for pattern, label in (
            (r"[A-Za-z]:\\Users\\", "Windows 绝对路径"),
            (r"/home/[a-z]", "Linux 绝对路径"),
            (_LOCAL_USER, "本机用户名"),
        ):
            if re.search(pattern, body):
                problems.append(f"{path.name} 含{label}")

    # 5) 体积
    total = sum(p.stat().st_size for p in SKILL_DIR.rglob("*") if p.is_file())
    if total > MAX_BYTES:
        problems.append(f"包体积 {total:,} 字节超出上限 {MAX_BYTES:,}")
    file_count = sum(1 for p in SKILL_DIR.rglob("*") if p.is_file())

    return {
        "ok": not problems,
        "name": front.get("name"),
        "version": front.get("version"),
        "files": file_count,
        "bytes": total,
        "references": sorted(referenced),
        "problems": problems,
        "warnings": warnings,
    }


def main() -> int:
    result = check()
    if "--json" in sys.argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"便携 Skill: {result.get('name')} v{result.get('version')}")
        print(f"文件 {result['files']} 个 · {result['bytes']:,} 字节 · "
              f"references {len(result['references'])} 个")
        for item in result["problems"]:
            print(f"[FAIL] {item}")
        for item in result["warnings"]:
            print(f"[warn] {item}")
        if result["ok"]:
            print("[ok] 自包含，可直接分发。" if not result["warnings"] else "[ok] 可分发（有警告）。")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
