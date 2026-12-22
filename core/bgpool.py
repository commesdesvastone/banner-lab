"""Обмежений фоновий пул для коротких запусків ffmpeg/ffprobe (мініатюри, смуга кадрів таймлайна).

Раніше кожна мініатюра запускала власний потік: 10 відео в черзі = 10+ ffmpeg одночасно, процесор забитий,
а QMediaPlayer.play() у потоці інтерфейсу чекав секундами (звіт 1.6.3, «завис на 5+ відео»).
Менше число пріоритету — раніше (смуга відкритого відео випереджає мініатюри черги).
"""
from __future__ import annotations
import itertools
import queue
import threading
from collections.abc import Callable
from .applog import get_logger

_log = get_logger(__name__)
MAX_WORKERS = 2
URGENT, NORMAL, WARM = 0, 1, 2      # WARM — підготовка наперед (паузи мовлення), коли інших задач немає


class BgPool:
    def __init__(self, workers: int = MAX_WORKERS, name: str = "bg"):
        self.workers, self.name = max(1, workers), name
        self._q: queue.PriorityQueue[tuple[int, int, Callable[[], object]]] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._started = 0
        self._lock = threading.Lock()

    def submit(self, fn: Callable[[], object], priority: int = NORMAL) -> None:
        self._q.put((priority, next(self._seq), fn))
        with self._lock:
            if self._started < self.workers:
                self._started += 1
                threading.Thread(target=self._loop, name=f"{self.name}-{self._started}", daemon=True).start()

    def pending(self) -> int:
        return self._q.qsize()

    def _loop(self) -> None:
        while True:
            _, _, fn = self._q.get()
            try:
                fn()
            except Exception:
                _log.warning("Фонова задача впала", exc_info=True)


_shared: BgPool | None = None


def shared() -> BgPool:
    global _shared
    if _shared is None:
        _shared = BgPool()
    return _shared
