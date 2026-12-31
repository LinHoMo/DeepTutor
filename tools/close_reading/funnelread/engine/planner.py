"""批次规划：把一本书的父块切成可恢复的阅读批次。

规划是纯函数：同样的 ``(父块字数, 目标批大小)`` 永远产出同样的批次。
批次大小按**字数**而非章数——中文书的章长短差异极大（S002 有 143 章）。

续读友好：每批是独立任务单元，完成一批登记一批；中断后从最近未完成批次继续。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

DEFAULT_TARGET_CHARS = 12_000
MIN_CHARS = 4_000
MAX_CHARS = 20_000


@dataclass
class Batch:
    """一个阅读批次：若干完整章节 + 该批全部原文。"""

    index: int                     # 从 1 开始
    chapter_ids: List[str] = field(default_factory=list)
    start_ref: str = ""
    end_ref: str = ""
    char_count: int = 0


@dataclass
class BatchPlan:
    source_id: str
    target_chars: int
    batches: List[Batch] = field(default_factory=list)

    def total_chapters(self) -> int:
        return sum(len(batch.chapter_ids) for batch in self.batches)

    def find_batch(self, chapter_id: str) -> int:
        for batch in self.batches:
            if chapter_id in batch.chapter_ids:
                return batch.index
        raise KeyError(chapter_id)

    def progress(self, completed: List[int]) -> Dict:
        done = set(completed)
        return {
            "total_batches": len(self.batches),
            "completed": len(done & {b.index for b in self.batches}),
            "chapters": self.total_chapters(),
            "percent": round(100 * len(done) / max(1, len(self.batches)), 1),
        }


def plan_batches(
    chapters: Dict[str, List[Tuple[str, str]]],
    source_id: str,
    target_chars: int = DEFAULT_TARGET_CHARS,
) -> BatchPlan:
    """按章节打包成批次。

    参数 ``chapters``: ``{chapter_id: [(anchor_ref, paragraph_text), ...]}``。
    同一章不拆开（保证执行体看到完整上下文）；单章超 MAX_CHARS 时独立成批。
    """
    if target_chars < MIN_CHARS:
        target_chars = MIN_CHARS
    plan = BatchPlan(source_id=source_id, target_chars=target_chars)
    current = Batch(index=1)
    for chapter_id in sorted(chapters):
        paragraphs = chapters[chapter_id]
        chapter_chars = sum(len(text) for _ref, text in paragraphs)
        if current.chapter_ids and current.char_count + chapter_chars > target_chars:
            plan.batches.append(current)
            current = Batch(index=current.index + 1)
        current.chapter_ids.append(chapter_id)
        current.char_count += chapter_chars
        if chapter_chars >= MAX_CHARS:
            # 单章超长：立即成批，不与后章混合
            plan.batches.append(current)
            current = Batch(index=current.index + 1)
    if current.chapter_ids:
        plan.batches.append(current)
    for batch in plan.batches:
        first = batch.chapter_ids[0]
        last = batch.chapter_ids[-1]
        batch.start_ref = f"{source_id}#{first}"
        batch.end_ref = f"{source_id}#{last}"
    return plan
