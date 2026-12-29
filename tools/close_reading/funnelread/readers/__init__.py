"""FunnelRead readers package —— 阅读执行体。

实现 ``engine.port.ReadingPort`` 协议的三种执行体：
- ``AgentReader``    —— 适配任意 agent harness（本仓库提供 DSH/CLI 两个适配示例）；
- ``DeterministicReader`` —— 规则抽取，用于测试与离线基线（零模型调用）；
- ``HumanReader``    —— 人类工作表导入：批注 Markdown → claims。
"""

from __future__ import annotations

from funnelread.engine.port import BaseReader, Brief, ReadingPort, ReadingTask
from funnelread.readers.agent import AgentReader
from funnelread.readers.deterministic import DeterministicReader
from funnelread.readers.human import HumanReader

__all__ = ["AgentReader", "BaseReader", "Brief", "DeterministicReader", "HumanReader",
           "ReadingPort", "ReadingTask"]
