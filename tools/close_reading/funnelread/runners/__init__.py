"""runner 解析：把「执行体从哪来」变成可配置项，不必改代码。

支持三种写法（``--runner`` 或 ``project.json`` 的 ``reader.runner``）：

- ``module:function``     导入任意 Python 可调用对象（最灵活）
- ``builtin:cli_llm``     内置：调用 OpenAI 兼容端点
- ``builtin:manual``      内置：prompt 落成文件，人/AI 填完再导入（离线可用）
- ``builtin:deterministic`` 内置：零模型基线

解析失败一律显式报错并给出下一步，不静默退回确定性读取器——那会让用户
以为做了智能精读，实际只抽了原句。
"""

from __future__ import annotations

import importlib
from typing import Callable, Dict, Optional

from funnelread.readers.agent import AgentReader

BUILTINS = ("cli_llm", "manual", "deterministic")


class RunnerError(RuntimeError):
    """runner 无法解析或初始化失败。"""


def resolve_runner(spec: str, *, project_config: Optional[Dict] = None,
                   workdir=None) -> "AgentReader | object":
    """把 runner 规格解析为可用的阅读执行体。

    ``project_config`` 是 ``project.json`` 的内容，用于读取端点配置；
    ``workdir`` 是 manual runner 的工作目录（默认用项目目录）。
    """
    spec = (spec or "").strip()
    if not spec:
        raise RunnerError(
            "未指定 runner。用 --runner module:function 或 --runner builtin:cli_llm；"
            "零模型基线用 --runner builtin:deterministic"
        )

    if spec.startswith("builtin:"):
        name = spec.split(":", 1)[1].strip()
        return _builtin(name, project_config=project_config, workdir=workdir)

    if ":" in spec:
        module_name, _, attr = spec.partition(":")
        if not module_name or not attr:
            raise RunnerError(f"runner 规格格式错误: {spec!r}（应为 module:function）")
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise RunnerError(f"无法导入 runner 模块 {module_name!r}: {exc}") from exc
        target = getattr(module, attr, None)
        if target is None:
            raise RunnerError(f"模块 {module_name!r} 没有属性 {attr!r}")
        if not callable(target):
            raise RunnerError(f"{spec!r} 不是可调用对象")
        # 直接是执行体实例/类时原样返回，否则当作 runner 回调包成 AgentReader
        if hasattr(target, "read_chapter"):
            return target
        if isinstance(target, type):
            try:
                instance = target()
            except TypeError as exc:
                raise RunnerError(f"无法实例化 {spec!r}: {exc}") from exc
            return instance
        return AgentReader(target)

    raise RunnerError(
        f"无法识别的 runner 规格: {spec!r}。"
        f"用 module:function 或 builtin:{'|'.join(BUILTINS)}"
    )


def _builtin(name: str, *, project_config: Optional[Dict], workdir) -> object:
    if name == "deterministic":
        from funnelread.readers import DeterministicReader

        return DeterministicReader()
    if name == "cli_llm":
        from funnelread.runners.cli_llm import CliLlmRunner

        config = dict(((project_config or {}).get("reader") or {}).get("cli_llm") or {})
        if workdir is not None:
            config.setdefault("project_root", str(workdir))
        return AgentReader(CliLlmRunner(config))
    if name == "manual":
        from funnelread.runners.manual import ManualRunner

        return AgentReader(ManualRunner(workdir))
    raise RunnerError(f"未知内置 runner: {name!r}（可选 {', '.join(BUILTINS)}）")
