"""FunnelRead projections —— 投影适配器（多端复用的边界）。

投影只渲染 JSON 真源，不创作。每个端一个适配器，共用 ``_bridge`` 的调用与
Store 登记逻辑；新增端 = 新增一个适配器，内核零改动。

- ``report_v1``：桌面通读 Markdown（frontmatter 绑定资产哈希）
- ``vault``：Obsidian 原子笔记知识库（手机可 read，块锚点跳原文）
- ``pack``：可装载能力包（``capabilities.json`` 绑定资产哈希）
"""

from __future__ import annotations

from funnelread.projections.html_report import render_html
from funnelread.projections.pack import render_pack
from funnelread.projections.report_v1 import render_report_v1
from funnelread.projections.vault import render_vault

__all__ = ["render_html", "render_pack", "render_report_v1", "render_vault"]
