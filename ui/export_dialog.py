"""Діалог експорту (редизайн 1.3): список відео з прогресом кожного, пресети, паралельність, шаблон назви."""
from __future__ import annotations
import os
import sys
import threading
import time
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QProgressBar,
                               QScrollArea, QWidget, QComboBox, QSpinBox, QLineEdit, QCheckBox, QFrame, QFileDialog)
from core.batch import plan_jobs, run_batch, default_workers, files_without_banners
from core.exporter import active_encoder
from .dialogs import play_done_chime, _fmt_eta
from .winnative import TaskbarProgress, notify, flash_if_inactive

PRESETS = [("Як оригінал", False), ("Чернетка 720p (швидко)", True)]


class _Worker(QThread):
    planned = Signal(list)            # [(index, out)]
    item = Signal(int, float, str)    # index, fraction, state
    overall = Signal(float, str)
    finished_ok = Signal()
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__(); self.fn = fn; self.cancel = threading.Event()

    def run(self):
        try:
            self.fn(self); self.finished_ok.emit()
        except Exception as e:
            self.failed.emit(str(e))


class _Row(QFrame):
    def __init__(self, name: str):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 9, 12, 9); lay.setSpacing(6)
        top = QHBoxLayout()
        self.lbl_name = QLabel(name); self.lbl_name.setObjectName("title")
        self.lbl_state = QLabel("У черзі"); self.lbl_state.setObjectName("dim")
        top.addWidget(self.lbl_name, 1); top.addWidget(self.lbl_state)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.setTextVisible(False); self.bar.setFixedHeight(6)
        self.lbl_sub = QLabel(""); self.lbl_sub.setObjectName("dim")
        lay.addLayout(top); lay.addWidget(self.bar); lay.addWidget(self.lbl_sub)
        self.t0 = None

    def reset(self, text: str = "У черзі"):
        self.t0 = None; self.bar.setValue(0); self.lbl_sub.setText("")
        self.lbl_state.setText(text); self.lbl_state.setStyleSheet("")

    def update_state(self, v: float, state: str):
        if self.t0 is None:
            self.t0 = time.monotonic()
        self.bar.setValue(int(v * 1000))
        if state.startswith("done"):
            took = _fmt_eta(time.monotonic() - self.t0)
            self.lbl_state.setText(f"Готово · {took}"); self.lbl_state.setStyleSheet("color:#19c37d; font-weight:700;")
            self.lbl_sub.setText(state.split(":", 1)[-1].strip())
            self.bar.setStyleSheet("QProgressBar::chunk { background:#19c37d; border-radius:3px; }")
        elif state.startswith("error"):
            self.lbl_state.setText("Помилка"); self.lbl_state.setStyleSheet("color:#f87171; font-weight:700;")
            self.lbl_sub.setText(state.split(":", 1)[-1].strip()[:160])
        else:
            el = time.monotonic() - self.t0
            eta = f" · ~{_fmt_eta(el * (1 - v) / v)}" if v > 0.03 else ""
            self.lbl_state.setText(f"{int(v * 100)}%{eta}"); self.lbl_state.setStyleSheet("color:#ffffff;")


class ExportDialog(QDialog):
    """files: список відео; single_out: шлях для одного відео (тоді папка/шаблон не потрібні).
    saved_map: {відео: появи}; used_profs: профілі для автозаповнення відео без власних появ."""

    def __init__(self, parent, files: list, profs: dict, saved_map: dict, used_profs: list,
                 single_out: str | None = None, ui_state: dict | None = None,
                 warnings: list | None = None, keep_empty: set | None = None, settings: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("Експорт" if single_out else f"Експорт пачки · {len(files)} відео")
        self.setMinimumSize(820, 520)
        self.files, self.profs, self.saved_map, self.used_profs = list(files), profs, saved_map, used_profs
        self.single_out = single_out
        self.keep_empty = set(keep_empty or ())       # очищені користувачем відео: без плашок, без автозаповнення
        self.ui_state = ui_state if ui_state is not None else {}
        self.worker = None
        self._ready: set[int] = set()                 # номери вже готових відео (повтор — лише решта)
        self.warnings = list(warnings or [])
        self.settings = settings if settings is not None else {}
        # папка пачки: з налаштувань (якщо задана й існує), інакше — остання використана
        pref = self.settings.get("export_folder", "")
        last = self.ui_state.get("export_folder", "")
        self.folder = (os.path.dirname(single_out) if single_out else
                       pref if pref and os.path.isdir(pref) else last)
        self.tb = TaskbarProgress(parent.window() if parent else self)
        self._build()

    # ---------- інтерфейс ----------
    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(22, 18, 22, 16); root.setSpacing(12)
        h1 = QLabel(self.windowTitle()); h1.setStyleSheet("font-size:20px; font-weight:800;")
        self.lbl_summary = QLabel(""); self.lbl_summary.setObjectName("dim")
        root.addWidget(h1); root.addWidget(self.lbl_summary)
        if self.warnings:
            box = QLabel("<b>Перевірте перед експортом:</b><br>" + "<br>".join("• " + w for w in self.warnings[:8]))
            box.setWordWrap(True); box.setTextFormat(Qt.TextFormat.RichText)
            box.setStyleSheet("background:rgba(255,190,60,0.10); border:1px solid rgba(255,190,60,0.45); "
                              "border-radius:10px; padding:10px; color:#f3e3c0;")
            root.addWidget(box)

        body = QHBoxLayout(); body.setSpacing(18)
        left = QVBoxLayout(); left.setSpacing(8)
        lh = QLabel("ЧЕРГА"); lh.setObjectName("h"); left.addWidget(lh)
        rows_w = QWidget(); self.rows_lay = QVBoxLayout(rows_w); self.rows_lay.setContentsMargins(0, 0, 0, 0); self.rows_lay.setSpacing(8)
        self.rows = []
        for f in self.files:
            r = _Row(Path(f).name); self.rows.append(r); self.rows_lay.addWidget(r)
        self.rows_lay.addStretch()
        sc = QScrollArea(); sc.setWidget(rows_w); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame)
        left.addWidget(sc, 1)
        body.addLayout(left, 1)

        right = QVBoxLayout(); right.setSpacing(10)
        rh = QLabel("НАЛАШТУВАННЯ"); rh.setObjectName("h"); right.addWidget(rh)
        g = QGridLayout(); g.setHorizontalSpacing(10); g.setVerticalSpacing(8)
        self.c_preset = QComboBox()
        for name, _ in PRESETS: self.c_preset.addItem(name)
        self.c_preset.setCurrentIndex(int(self.ui_state.get("export_preset", 0)) % len(PRESETS))
        g.addWidget(QLabel("Пресет:"), 0, 0); g.addWidget(self.c_preset, 0, 1)
        try:
            enc = active_encoder()[1]
        except Exception:
            enc = "авто"
        lbl_enc = QLabel(enc); lbl_enc.setWordWrap(True)
        g.addWidget(QLabel("Кодер:"), 1, 0); g.addWidget(lbl_enc, 1, 1)
        self.s_par = QSpinBox(); self.s_par.setRange(1, 4); self.s_par.setValue(default_workers())
        self.s_par.setToolTip("Скільки відео експортувати одночасно — лише для цього експорту.\n"
                              "Типово — Налаштування → Експорт → «Паралельно» (авто за відеокартою).")
        g.addWidget(QLabel("Паралельно:"), 2, 0); g.addWidget(self.s_par, 2, 1)
        self.e_tpl = QLineEdit(self.ui_state.get("export_template", "{profile}"))
        self.e_tpl.setToolTip("{video} — назва відео, {profile} — профілі плашок, {n} — номер у пачці")
        g.addWidget(QLabel("Назва:"), 3, 0); g.addWidget(self.e_tpl, 3, 1)
        self.b_folder = QPushButton(self._folder_text()); self.b_folder.clicked.connect(self._pick_folder)
        g.addWidget(QLabel("Папка:"), 4, 0); g.addWidget(self.b_folder, 4, 1)
        if self.single_out:
            for w in (self.s_par, self.e_tpl, self.b_folder):
                w.setEnabled(False)
            self.e_tpl.setText(Path(self.single_out).stem)
        right.addLayout(g)
        self.k_loud = QCheckBox("Вирівняти гучність (−14 LUFS)")
        self.k_loud.setToolTip("Рівень, який рекомендують Reels / TikTok / Shorts: ролик не звучатиме тихіше за інші.\n"
                               "Основний звук під Overlay-плашкою зі звуком приглушується завжди.")
        self.k_loud.setChecked(bool(self.ui_state.get("export_loudness", True)))
        right.addWidget(self.k_loud)
        self.k_notify = QCheckBox("Сповістити, коли все готово"); self.k_notify.setChecked(bool(self.ui_state.get("export_notify", True)))
        right.addWidget(self.k_notify); right.addStretch()
        rw = QWidget(); rw.setLayout(right); rw.setFixedWidth(300)
        body.addWidget(rw)
        root.addLayout(body, 1)

        foot = QHBoxLayout(); foot.setSpacing(8)
        self.lbl_total = QLabel(""); self.lbl_total.setObjectName("dim")
        self.b_cancel = QPushButton("Скасувати"); self.b_cancel.setObjectName("danger_soft"); self.b_cancel.clicked.connect(self._cancel)
        self.b_open = QPushButton("Відкрити папку"); self.b_open.clicked.connect(self._open_folder); self.b_open.setEnabled(bool(self.folder))
        self.b_start = QPushButton("Почати експорт"); self.b_start.setObjectName("primary"); self.b_start.clicked.connect(self._start)
        foot.addWidget(self.lbl_total, 1); foot.addWidget(self.b_cancel); foot.addWidget(self.b_open); foot.addWidget(self.b_start)
        root.addLayout(foot)
        self._update_summary()

    def _folder_text(self):
        return os.path.basename(self.folder.rstrip("\\/")) or self.folder or "Вибрати…"

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Папка для готових відео", self.folder or "")
        if d:
            self.folder = d; self.b_folder.setText(self._folder_text()); self.b_open.setEnabled(True)
            self._update_summary()

    def _update_summary(self):
        n = len(self.files)
        where = self.folder or "папку ще не вибрано"
        self.lbl_summary.setText(f"{n} відео · {where}")

    # ---------- запуск ----------
    def _confirm_empty(self) -> bool:
        """Попередження «Ці відео будуть експортовані без плашки» (вимикається: Налаштування → Експорт)."""
        empty = files_without_banners(self.files, self.saved_map, self.used_profs, self.keep_empty)
        if not empty or not self.settings.get("warn_no_banner", True):
            return True
        from .dialogs import confirm_no_banner_export
        return confirm_no_banner_export(self, [os.path.basename(f) for f in empty])

    def _start(self):
        if not self.single_out and not self.folder:
            self._pick_folder()
            if not self.folder:
                return
        if not self._confirm_empty():
            return
        draft = PRESETS[self.c_preset.currentIndex()][1]
        workers, tpl = self.s_par.value(), self.e_tpl.text().strip() or "{profile}"
        loud = self.k_loud.isChecked()
        self.ui_state.update(export_folder=self.folder if not self.single_out else self.ui_state.get("export_folder", ""),
                             export_preset=self.c_preset.currentIndex(), export_parallel=workers,
                             export_template=tpl if not self.single_out else self.ui_state.get("export_template", "{profile}"),
                             export_notify=self.k_notify.isChecked(), export_loudness=loud)
        for w in (self.b_start, self.c_preset, self.s_par, self.e_tpl, self.b_folder, self.k_loud):
            w.setEnabled(False)
        self._set_cancel_btn("Скасувати", "danger_soft")
        todo = [i for i in range(len(self.files)) if i not in self._ready]
        for i in todo:
            self.rows[i].reset()
        files, profs, saved, used, folder, single = [self.files[i] for i in todo], self.profs, self.saved_map, self.used_profs, self.folder, self.single_out
        keep_empty = set(self.keep_empty)

        def job(wk: _Worker):
            jobs = plan_jobs(files, saved, used, profs, folder or os.path.dirname(single), name_template=tpl,
                             keep_empty=keep_empty, numbers=todo)
            if single:
                src, _, pr, info = jobs[0]
                jobs = [(src, single, pr, info)]
            wk.planned.emit([(todo[k], j[1]) for k, j in enumerate(jobs)])
            run_batch(jobs, profs, lambda v, m: wk.overall.emit(v, m), wk.cancel,
                      workers=1 if single else workers, item_cb=lambda k, v, st: wk.item.emit(todo[k], v, st),
                      draft=draft, loudness=loud)

        self.t0 = time.monotonic()
        self.worker = _Worker(job)
        self.worker.planned.connect(self._on_planned)
        self.worker.item.connect(self._on_item)
        self.worker.overall.connect(self._on_overall)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.lbl_total.setText("Аналіз відео…")
        self.worker.start()

    def _on_planned(self, pairs):
        for i, out in pairs:
            self.rows[i].lbl_sub.setText("→ " + os.path.basename(out))

    def _on_item(self, i, v, st):
        self.rows[i].update_state(v, st)
        if st.startswith("done"):
            self._ready.add(i)

    def _on_overall(self, v, msg):
        self.tb.set(v)
        el = time.monotonic() - self.t0
        eta = f" · залишилось ~{_fmt_eta(el * (1 - v) / v)}" if v > 0.03 else ""
        done = sum(1 for r in self.rows if r.lbl_state.text().startswith("Готово"))
        self.lbl_total.setText(f"Загалом: {done} / {len(self.rows)}{eta}")

    def _finish(self):
        self.tb.clear()
        self._set_cancel_btn("Закрити", "")
        self.b_open.setEnabled(bool(self.folder))

    def _set_cancel_btn(self, text: str, obj: str):
        self.b_cancel.setText(text); self.b_cancel.setObjectName(obj)
        self.b_cancel.style().unpolish(self.b_cancel); self.b_cancel.style().polish(self.b_cancel)

    def _offer_retry(self, text: str):
        """Помилка або скасування: решту можна доекспортувати, не відкриваючи діалог і не чіпаючи готові відео."""
        left = len(self.files) - len(self._ready)
        if left:
            self.b_start.setText(f"{text} ({left})" if len(self.files) > 1 else text)
            for w in (self.b_start, self.c_preset, self.k_loud):
                w.setEnabled(True)
            if not self.single_out:
                for w in (self.s_par, self.e_tpl, self.b_folder):
                    w.setEnabled(True)

    def _on_done(self):
        self._finish()
        took = _fmt_eta(time.monotonic() - self.t0)
        self.lbl_total.setText(f"Готово: {len(self.rows)} відео за {took}")
        play_done_chime()
        if self.k_notify.isChecked() and not self.window().isActiveWindow():
            notify(self, "BANNER LAB — експорт", f"Готово: {len(self.rows)} відео за {took}")
            flash_if_inactive(self.window())

    def _on_failed(self, msg):
        self._finish()
        if self.worker and self.worker.cancel.is_set():
            self.lbl_total.setText("Експорт скасовано")
            for i, r in enumerate(self.rows):
                if i not in self._ready:
                    r.reset("Скасовано")
            self._offer_retry("Продовжити")
        else:
            self.tb.error()
            self.lbl_total.setText("Є помилки — деталі в рядках вище")
            self.lbl_total.setToolTip(msg)
            self._offer_retry("Повторити невдалі" if len(self.files) > 1 else "Повторити")

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set(); self.lbl_total.setText("Скасування…")
        else:
            self.reject()

    def _open_folder(self):
        if self.folder and os.path.isdir(self.folder):
            if sys.platform == "win32":
                os.startfile(self.folder)  # noqa
            else:
                import subprocess; subprocess.Popen(["xdg-open", self.folder])

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel.set()
            self.worker.wait(5000)
        self.tb.clear()
        super().reject()
