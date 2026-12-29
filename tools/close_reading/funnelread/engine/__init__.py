"""FunnelRead engine package — 阅读编排层。

把「读一本书」拆成可恢复的任务图：切批 → 逐批精读 → 章节简报 → 聚类合并 →
处置反推 → 装配。本层不含任何模型调用：所有智能工作经 ``ReadingPort``
委托给注入的阅读执行体（agent / 人 / 确定性读取器）。
"""

from __future__ import annotations

from funnelread.engine.port import Brief, ReadingPort, ReadingTask
from funnelread.engine.planner import Batch, BatchPlan, plan_batches
from funnelread.engine.disposition import build_disposition, claim_inventory
from funnelread.engine.merge import cluster_claims, merge_briefs

__all__ = [
    "Batch",
    "BatchPlan",
    "Brief",
    "ReadingPort",
    "ReadingTask",
    "build_disposition",
    "claim_inventory",
    "cluster_claims",
    "merge_briefs",
    "plan_batches",
]
