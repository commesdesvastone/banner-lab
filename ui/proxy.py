import os
import queue
import threading
import time
from PySide6.QtCore import QObject, Signal
from core import proxy as P
from core.probe import probe
from core.applog import get_logger

_log = get_logger(__name__)


class ProxyManager(QObject):
    ready = Signal(str, str, str)   # src, kind, proxy_path
    status = Signal(str)

    def __init__(self):
        super().__init__()
        self.q, self.pending, self.failed = queue.Queue(), set(), set()
        self.enabled = True
        threading.Thread(target=self._loop, daemon=True).start()

    def path_for(self, src, kind):
        return P.existing(src, kind) if (self.enabled and src and os.path.exists(src)) else None

    def request(self, src, kind, has_audio=True):
        key = (src, kind)
        if not self.enabled or key in self.pending or key in self.failed or P.existing(src, kind): return
        self.pending.add(key); self.q.put((src, kind, has_audio))

    def prefetch(self, paths):
        """Відео черги: легка копія заздалегідь — лише для важких (рішення й probe — у фоновому потоці)."""
        for src in paths:
            self.request(src, "main", None)

    def _loop(self):
        while True:
            src, kind, au = self.q.get()
            try:
                if au is None:                   # prefetch: ще не відомо, чи відео важке
                    info = probe(src)
                    if not P.needs_proxy(src, info.width, info.height, info.duration):
                        continue
                    au = info.has_audio
                self.status.emit(f"⚡ Створюю легке прев'ю: {os.path.basename(src)} …")
                t0 = time.perf_counter()
                dst = P.make_proxy(src, kind, au)
                _log.info("Проксі %s (%s): %.1f с", os.path.basename(src), kind, time.perf_counter() - t0)
                self.ready.emit(src, kind, dst)
            except Exception:
                _log.warning("Проксі не створено: %s (%s)", os.path.basename(src), kind, exc_info=True)
                self.failed.add((src, kind))
            finally:
                self.pending.discard((src, kind))
                self.status.emit("" if self.q.empty() else self.status_text())

    def status_text(self): return "⚡ Створюю легке прев'ю…"
