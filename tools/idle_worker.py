"""Serialize inference and release the model's native libraries after idle time."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context
import threading
import time
from typing import Callable


class IdleWorker:
    def __init__(self, task: Callable, idle_seconds: float):
        self._task = task
        self._idle_seconds = idle_seconds
        self._lock = threading.Lock()
        self._pool: ProcessPoolExecutor | None = None
        self._deadline = 0.0
        self._timer: threading.Timer | None = None

    @property
    def active(self) -> bool:
        return self._pool is not None

    def _schedule(self, seconds: float) -> None:
        self._timer = threading.Timer(seconds, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def _expire(self) -> None:
        with self._lock:
            remaining = self._deadline - time.monotonic()
            if remaining > 0:
                self._schedule(remaining)
                return
            self._timer = None
            if self._pool is not None:
                self._pool.shutdown()
                self._pool = None

    def run(self, *args):
        with self._lock:
            if self._pool is None:
                self._pool = ProcessPoolExecutor(max_workers=1, mp_context=get_context('spawn'))
            try:
                return self._pool.submit(self._task, *args).result()
            except BrokenProcessPool:
                self._pool.shutdown(wait=False)
                self._pool = None
                raise
            finally:
                self._deadline = time.monotonic() + self._idle_seconds
                if self._timer is None:
                    self._schedule(self._idle_seconds)
