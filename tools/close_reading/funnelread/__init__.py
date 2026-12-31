"""FunnelRead 知识内核（架构 2.0 地基）。

与 0.x 的 Skill + 脚本相比，这一层把「精读」拆成可替换的四块：

- ``funnelread.core``   —— 确定性知识内核：标识、引用、契约、资产、内容寻址存储、门禁、发布。
- ``funnelread.engine`` —— 阅读编排：分批、续读、章节简报、跨章合并、处置反推。
- ``funnelread.readers`` —— 阅读执行体：智能体、确定性、人类三种实现，经 ``ReadingPort`` 解耦。
- ``funnelread.projects`` —— 个人项目布局：身份、目录、生成层与个人层命名空间。

设计依据见 ``ARCHITECTURE.md``，宗旨见 ``CHARTER.md``。内核不含任何模型调用，
所有需要智能体的工作都通过 ``readers.ReadingPort`` 注入。
"""

from __future__ import annotations

__all__ = ["__version__", "ARCH_VERSION"]


def _read_version() -> str:
    """版本唯一真源是 pyproject.toml。

    以前版本号在 SKILL.md / pyproject.toml / 本文件各写一遍，改一处漏一处。
    现在这里只读取，不持有第二个数字；``tests/test_v2_version_single_source.py``
    保证三处一致。
    """
    from pathlib import Path

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    try:
        import re

        text = pyproject.read_text(encoding="utf-8")
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        if match:
            return match.group(1)
    except OSError:
        pass
    return "0.0.0"


__version__ = _read_version()
# 架构版本：本包引入的架构代际，便于文档与迁移脚本对齐。
ARCH_VERSION = "2.0.0"
