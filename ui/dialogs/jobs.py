"""Фонові задачі з вікном прогресу (експорт, пачка)."""
import threading
import time
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QProgressDialog)
from .notify import play_done_chime, show_notice
from core.applog import get_logger

_log = get_logger(__name__)


class JobThread(QThread):
    progress = Signal(int, str)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__(); self.fn, self.cancel = fn, threading.Event()

    def run(self):
        try:
            res = self.fn(lambda v, msg="": self.progress.emit(int(max(0.0, min(1.0, v)) * 1000), msg), self.cancel)
            self.finished_ok.emit(res if isinstance(res, str) else "")
        except Exception as e:
            if not self.cancel.is_set():
                _log.error("Фонова задача впала", exc_info=True)
            self.failed.emit(str(e))


def _fmt_eta(sec: float) -> str:
    sec = max(0, int(round(sec)))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def run_job(parent, title, fn, on_done=None):
    dlg = QProgressDialog(f"{title}… Підготовка…", "Скасувати", 0, 1000, parent)
    dlg.setWindowTitle(title)
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.setMinimumWidth(400)

    th = JobThread(fn)
    parent._job = th
    from ..winnative import TaskbarProgress, notify, flash_if_inactive
    tb = TaskbarProgress(parent.window())
    t0 = time.monotonic()
    state = {"done": False, "user_canceled": False}

    def on_progress(v, m):
        if state["done"]:
            return
        dlg.setValue(v)
        frac = v / 1000.0
        tb.set(frac)
        eta = ""
        if frac > 0.015:
            elapsed = time.monotonic() - t0
            rem = elapsed * (1.0 - frac) / frac
            eta = f" · залишилось ~{_fmt_eta(rem)}"
        if m:
            dlg.setLabelText(f"{m}{eta}")

    def on_user_cancel():
        if not state["done"]:
            state["user_canceled"] = True
            th.cancel.set()

    def close_dlg_safely():
        state["done"] = True
        tb.clear()
        try:
            dlg.canceled.disconnect(on_user_cancel)
        except Exception:
            pass
        dlg.close()

    def ok(note):
        if note:
            state["note"] = note
        was_canceled = state["user_canceled"] or th.cancel.is_set()
        close_dlg_safely()
        if was_canceled:
            return
        play_done_chime()
        took = _fmt_eta(time.monotonic() - t0)
        if not parent.window().isActiveWindow():
            notify(parent, f"BANNER LAB — {title}", f"Готово за {took}")
            flash_if_inactive(parent.window())
        show_notice(parent, title, f"Готово за {took}! {state.get('note', 'Відео успішно експортовано.')}", "success")
        if on_done:
            on_done()

    def bad(msg):
        was_canceled = state["user_canceled"] or th.cancel.is_set()
        close_dlg_safely()
        if not was_canceled and "скасовано" not in msg.lower():
            show_notice(parent, f"{title} — Помилка", msg, "error")

    th.progress.connect(on_progress)
    dlg.canceled.connect(on_user_cancel)
    th.finished_ok.connect(ok)
    th.failed.connect(bad)
    th.start()
    dlg.show()
