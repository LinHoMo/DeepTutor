"""内容寻址存储（Content-Addressed Store）。

v2 的性能与多端复用地基：**同一字节的文件只存一份，以 SHA-256 前 16 位为名**。
所有可重建产物（报告、vault、能力包）只存 ``object_id`` + 目标路径，不复制内容；
旧版投影目录可在任何设备上由 store + 指针重建。

目录形态::

    .funnelread/objects/ab/abcdef0123456789   # 原始字节
    .funnelread/links/<source>/report.md      # {"object": "ab…", "size": 54344}

为什么不用硬链接：Windows FAT/exFAT 不支持、云盘同步会破坏、跨盘不可能。
对象存储是最低公分母——任何有文件系统的设备都能承载。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Dict, Optional

HASH_CHUNK = 1 << 20  # 1MB 流式读取


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def object_id(digest: str, width: int = 16) -> str:
    """对象名 = 哈希前 16 位（大写）。碰撞概率 ~2^-64，与资产规模下足够。"""
    return digest[:width].upper()


class Store:
    """项目级内容寻址存储。一个 results_dir 一个 store（``.funnelread/``）。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.objects = self.root / "objects"
        self.links = self.root / "links"

    # ---------- 写 ----------

    def put_bytes(self, data: bytes) -> str:
        digest = sha256_bytes(data)
        oid = object_id(digest)
        shard = self.objects / oid[:2]
        target = shard / oid
        if not target.exists():
            shard.mkdir(parents=True, exist_ok=True)
            # 原子写入：临时文件 + rename，避免中断产生半对象
            fd, tmp = tempfile.mkstemp(dir=shard, suffix=".tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp, target)
        return oid

    def put_file(self, path: str | Path) -> str:
        path = Path(path)
        digest = sha256_file(path)
        oid = object_id(digest)
        shard = self.objects / oid[:2]
        target = shard / oid
        if not target.exists():
            shard.mkdir(parents=True, exist_ok=True)
            # 同盘 rename 原子移动；跨盘 fallback 到 copy
            try:
                os.replace(path, target)
            except OSError:
                target.write_bytes(path.read_bytes())
        return oid

    def link(self, source_id: str, name: str, oid: str, meta: Optional[Dict] = None) -> Path:
        """登记指针：``links/<source>/<name>`` 记录 object 引用与元数据。"""
        link_path = self.links / source_id / name
        link_path.parent.mkdir(parents=True, exist_ok=True)
        record = {"object": oid, "meta": meta or {}}
        link_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return link_path

    # ---------- 读 ----------

    def get_bytes(self, oid: str) -> bytes:
        target = self.objects / oid[:2] / oid
        if not target.exists():
            raise FileNotFoundError(f"object missing: {oid}")
        return target.read_bytes()

    def get_text(self, oid: str, encoding: str = "utf-8") -> str:
        return self.get_bytes(oid).decode(encoding)

    def resolve(self, link: str | Path) -> Optional[bytes]:
        """按指针取回内容；指针不存在或对象缺失返回 None。"""
        link = Path(link)
        if not link.exists():
            return None
        try:
            record = json.loads(link.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        oid = record.get("object")
        if not oid or not (self.objects / oid[:2] / oid).exists():
            return None
        return self.get_bytes(oid)

    # ---------- 维护 ----------

    def gc(self, *, dry_run: bool = False) -> Dict[str, int]:
        """回收未被任何 link 引用的对象。返回删除/候选数量。"""
        referenced = set()
        if self.links.exists():
            for link_file in self.links.rglob("*"):
                if link_file.is_file():
                    try:
                        record = json.loads(link_file.read_text(encoding="utf-8"))
                        if record.get("object"):
                            referenced.add(record["object"])
                    except (json.JSONDecodeError, OSError):
                        continue
        removed = 0
        if self.objects.exists():
            for obj in self.objects.rglob("*"):
                if obj.is_file() and obj.name not in referenced:
                    if not dry_run:
                        obj.unlink()
                    removed += 1
        return {"removed": removed, "referenced": len(referenced)}

    def stats(self) -> Dict:
        count = 0
        total = 0
        if self.objects.exists():
            for obj in self.objects.rglob("*"):
                if obj.is_file():
                    count += 1
                    total += obj.stat().st_size
        return {"objects": count, "bytes": total}
