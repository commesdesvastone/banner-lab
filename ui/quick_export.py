"""Експорт в один клік: усі відео черги → остання папка, з останніми налаштуваннями діалогу експорту.

Прогрес показує сама кнопка «Експорт» («Експорт 3/10 · 42%»), повторний клік — скасування (з підтвердженням).
Ті самі core.batch.plan_jobs / run_batch, що й у діалозі експорту: результат файлів ідентичний."""
from __future__ import annotations
import os
import threading
import time
from PySide6.QtCore import QObject, QThread, Signal
from core.applog import get_logger
from core.batch import plan_jobs, run_batch, files_without_banners

_log = get_logger(__name__)


class _Worker(QThread):
    planned = Signal(int)
    item = Signal(int, float, str)
    overall = Signal(float)
    finished_ok = Signal()
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__(); self.fn = fn; self.cancel = threading.Event()

    def run(self):
        try:
            self.fn(self); self.finished_ok.emit()
        except Exception as e:
            self.failed.emit(str(e))


class QuickExport(QObject):
    """progress(текст для кнопки, частка 0..1); done(готово, всього, папка, помилка або "")."""
    progress = Signal(str, float)
    done = Signal(int, int, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker: _Worker | None = None
        self.folder = ""
        self.total = 0
        self._done_n = 0
        self._ok = 0
        self._frac = 0.0
        self._t0 = 0.0

    def running(self) -> bool:
        return bool(self.worker and self.worker.isRunning())

    @staticmethod
    def resolve_folder(settings: dict, ui_state: dict) -> str:
        """Налаштування → Експорт → «Папка для готових відео», інакше остання папка експорту."""
        for f in (settings.get("export_folder", ""), ui_state.get("export_folder", "")):
            if f and os.path.isdir(f):
                return f
        return ""

    @staticmethod
    def empty_files(files, saved_map, used_profs, keep_empty) -> list:
        return files_without_banners(files, saved_map, used_profs, keep_empty)

    def start(self, files: list, profs: dict, saved_map: dict, used_profs: list, keep_empty: set,
              folder: str, ui_state: dict, workers: int):
        if self.running():
            return
        self.folder, self.total, self._done_n, self._ok = folder, len(files), 0, 0
        tpl = ui_state.get("export_template", "{profile}") or "{profile}"
        draft = int(ui_state.get("export_preset", 0)) == 1          # export_dialog.PRESETS: 1 — чернетка 720p
        loud = bool(ui_state.get("export_loudness", True))
        t_start = time.perf_counter()

        def job(wk: _Worker):
            t0 = time.perf_counter()
            jobs = plan_jobs(files, saved_map, used_profs, profs, folder, name_template=tpl, keep_empty=keep_empty)
            _log.info("Експорт: план %d відео за %.2f с", len(jobs), time.perf_counter() - t0)
            wk.planned.emit(len(jobs))
            run_batch(jobs, profs, lambda v, m: wk.overall.emit(v), wk.cancel, workers=workers,
                      item_cb=lambda i, v, st: wk.item.emit(i, v, st), draft=draft, loudness=loud)

        self.worker = w = _Worker(job)
        w.overall.connect(self._on_overall)
        w.item.connect(self._on_item)
        w.finished_ok.connect(lambda: self._finish(""))
        w.failed.connect(self._finish)
        self._frac = 0.0
        self._t0 = t_start
        self.progress.emit(f"Експорт 0/{self.total}", 0.0)
        w.start()

    def cancel(self):
        if self.running():
            self.worker.cancel.set()                    # type: ignore[union-attr]
            self.progress.emit("Скасування…", self._frac)

    def wait(self, ms: int = 5000):
        if self.worker:
            self.worker.wait(ms)

    def _on_item(self, i: int, v: float, st: str):
        if st.startswith(("done", "error")):
            self._done_n += 1
            self._ok += st.startswith("done")
        self._emit()

    def _on_overall(self, v: float):
        self._frac = v
        self._emit()

    def _emit(self):
        if self.worker and self.worker.cancel.is_set():
            return
        self.progress.emit(f"Експорт {self._done_n}/{self.total} · {int(self._frac * 100)}%", self._frac)

    def _finish(self, err: str):
        cancelled = bool(self.worker and self.worker.cancel.is_set())
        _log.info("Експорт в один клік: %d/%d за %.1f с%s", self._done_n, self.total,
                  time.perf_counter() - self._t0, " (скасовано)" if cancelled else "")
        self.done.emit(self._ok, self.total, self.folder, "скасовано" if cancelled else err)
