"""FunnelRead projects package —— 个人项目布局与生命周期。

一个「个人项目」= 一份你要真实阅读的材料 + 它的全部阅读痕迹 + 你自己的批注。
项目是自包含的、可移动的、可备份的；生成物永远可由内核重建。
"""

from __future__ import annotations

from funnelread.projects.personal import (
    ProjectManifest,
    PersonalProject,
    NAMESPACE_GENERATED,
    NAMESPACE_PERSONAL,
    create_project,
    load_project,
)

__all__ = [
    "NAMESPACE_GENERATED",
    "NAMESPACE_PERSONAL",
    "PersonalProject",
    "ProjectManifest",
    "create_project",
    "load_project",
]
