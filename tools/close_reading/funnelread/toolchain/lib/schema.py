#!/usr/bin/env python3
"""输出契约的唯一读取入口。

枚举、必填键、正则只在 `references/output-schema.json` 里维护一份：
本模块负责加载与缓存，`validate_output.py` 与 `render_schema_doc.py`
都从这里取值，避免"文档一套、校验器另一套"。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Pattern

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "references" / "output-schema.json"


@lru_cache(maxsize=4)
def load_schema(path: str | None = None) -> Dict:
    target = Path(path) if path else SCHEMA_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def enums(path: str | None = None) -> Dict[str, List[str]]:
    return load_schema(path)["enums"]


def enum(name: str, path: str | None = None) -> List[str]:
    values = enums(path).get(name)
    if values is None:
        raise KeyError(f"output-schema.json 缺少枚举 {name}")
    return list(values)


def required_keys(name: str, path: str | None = None) -> List[str]:
    keys = load_schema(path)["required_keys"].get(name)
    if keys is None:
        raise KeyError(f"output-schema.json 缺少必填键组 {name}")
    return list(keys)


def pattern(name: str, path: str | None = None) -> Pattern[str]:
    source = load_schema(path)["patterns"].get(name)
    if source is None:
        raise KeyError(f"output-schema.json 缺少正则 {name}")
    return re.compile(source)


def accepted_versions(path: str | None = None) -> List[str]:
    return list(load_schema(path)["accepted_schema_versions"])
