"""进度事件：把"正在发生什么"暴露给任何客户端。

**为什么需要**：一本 143 章的书跑半小时，用户不知道进行到哪、会不会卡住。
静默执行是体验硬伤，不是能力问题。

设计：
- 引擎只发结构化事件，不关心谁消费（CLI / Web / 日志）；
- 订阅者失败不能拖垮阅读（回调异常被吞并记录，不中断）；
- 事件是纯数据（dict），跨进程/跨语言都能传。
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

# 事件类型（字符串常量，便于跨语言消费）
CHAPTER_START = "chapter_start"
CHAPTER_DONE = "chapter_done"
CHAPTER_FAILED = "chapter_failed"
CHAPTER_SKIPPED = "chapter_skipped"
PHASE = "phase"

Listener = Callable[[Dict], None]


@dataclass
class Progress:
    """一次阅读的进度状态，附带事件分发。"""

    source_id: str
    total_chapters: int = 0
    completed: int = 0
    failed: int = 0
    claims: int = 0
    input_chars: int = 0
    started_at: float = field(default_factory=time.monotonic)
    _listeners: List[Listener] = field(default_factory=list, repr=False)

    # ---------- 订阅 ----------

    def subscribe(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def emit(self, kind: str, **payload) -> None:
        """发出事件。订阅者异常被吞掉——进度显示不能拖垮阅读。"""
        event = {
            "kind": kind,
            "source_id": self.source_id,
            "completed": self.completed,
            "total": self.total_chapters,
            "failed": self.failed,
            "claims": self.claims,
            "elapsed": round(time.monotonic() - self.started_at, 2),
            **payload,
        }
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - 订阅者是外部代码
                if _DEBUG:
                    raise
                continue

    # ---------- 指标 ----------

    @property
    def elapsed(self) -> float:
        return round(time.monotonic() - self.started_at, 2)

    @property
    def percent(self) -> float:
        return round(100 * self.completed / self.total_chapters, 1) if self.total_chapters else 0.0

    def summary(self) -> Dict:
        return {
            "source_id": self.source_id,
            "chapters_completed": self.completed,
            "chapters_total": self.total_chapters,
            "failed": self.failed,
            "claims": self.claims,
            "input_chars": self.input_chars,
            "elapsed_seconds": self.elapsed,
        }


_DEBUG = bool(sys.flags.dev_mode)


def console_listener(stream=None, *, quiet: bool = False) -> Listener:
    """终端进度渲染：TTY 单行刷新，非 TTY 逐行输出。

    不引入任何依赖；宽度固定，避免行内残留。
    """
    stream = stream or sys.stderr
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    state = {"last_len": 0}

    def listener(event: Dict) -> None:
        kind = event.get("kind")
        if quiet and kind == CHAPTER_START:
            return
        total = event.get("total") or 0
        done = event.get("completed") or 0
        if kind == CHAPTER_START:
            text = f"[{done}/{total}] 精读 {event.get('chapter_id', '')} {_short(event.get('title', ''))}"
        elif kind == CHAPTER_DONE:
            claims = event.get("claims") or 0
            text = f"[{done}/{total}] 完成 {event.get('chapter_id', '')} · {claims} 条 claim · {event.get('elapsed', 0)}s"
        elif kind == CHAPTER_FAILED:
            text = f"[{done}/{total}] 失败 {event.get('chapter_id', '')}: {_short(str(event.get('error', '')))}"
        elif kind == CHAPTER_SKIPPED:
            return
        elif kind == PHASE:
            text = f"— {event.get('name', '')}"
        else:
            return
        if is_tty:
            padding = max(0, state["last_len"] - len(text))
            stream.write("\r" + text + " " * padding)
            stream.flush()
            state["last_len"] = len(text)
        else:
            stream.write(text + "\n")
            stream.flush()

    return listener


def _short(text: str, limit: int = 28) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
