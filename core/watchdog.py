"""Сторож потоку інтерфейсу: якщо GUI-потік не відповідає довше за поріг, пише в журнал, де він застряг.

Без Qt: інтерфейс викликає beat() з таймера (ui/main_window.py), фоновий потік перевіряє давність останнього beat().
"""
from __future__ import annotations
import sys
import threading
import time
import traceback
from .applog import get_logger

_log = get_logger(__name__)


class Watchdog:
    def __init__(self, threshold_s: float = 2.0, thread_id: int | None = None):
        self.threshold_s = threshold_s
        self.thread_id = thread_id if thread_id is not None else threading.get_ident()
        self._last = time.monotonic()
        self._reported = False
        self._stop = threading.Event()
        self.stalls = 0

    def beat(self) -> None:
        if self._reported:
            _log.warning("Інтерфейс знову відповідає (завис на %.1f с)", time.monotonic() - self._last)
            self._reported = False
        self._last = time.monotonic()

    def check(self) -> bool:
        """Одна перевірка; True — зависання щойно записано в журнал."""
        dt = time.monotonic() - self._last
        if dt < self.threshold_s or self._reported:
            return False
        self._reported = True
        self.stalls += 1
        frame = sys._current_frames().get(self.thread_id)
        stack = "".join(traceback.format_stack(frame, limit=25)) if frame else "(стек недоступний)\n"
        _log.warning("Інтерфейс не відповідає %.1f с. Потік інтерфейсу зараз тут:\n%s", dt, stack)
        return True

    def start(self) -> Watchdog:
        def loop() -> None:
            while not self._stop.wait(0.5):
                self.check()
        threading.Thread(target=loop, name="ui-watchdog", daemon=True).start()
        return self

    def stop(self) -> None:
        self._stop.set()
