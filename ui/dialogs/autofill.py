"""Діалог автозаповнення плашки на таймлайні."""
import copy
import os
from PySide6.QtWidgets import (QDialog, QFormLayout, QDoubleSpinBox, QComboBox, QCheckBox, QHBoxLayout, QPushButton, QVBoxLayout,
                               QLabel)
from core.models import PAUSE, OVERLAY
from core.pattern import planned_times
from core.probe import probe
from core.timing import clip_play_length, pause_video_min, tail_guard


class AutoFillDialog(QDialog):
    """Запит при додаванні плашки на таймлайн: на всю довжину відео (з налаштуваннями профілю) або 1 раз."""
    def __init__(self, parent, profile, video_duration: float, default_mode: str, busy=None):
        super().__init__(parent)
        self.setWindowTitle(f"Додати плашку · {profile.name}")
        self.setMinimumWidth(400)
        self.profile = profile
        self.video_duration = video_duration
        self.busy = busy                               # Pause інших плашок, що лишаються на відео
        self.action = "cancel"  # "full" | "single" | "cancel"

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        hdr = QLabel(f"Додати плашку <b>«{profile.name}»</b> на всю довжину відео ({video_duration:.1f} с)?")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        f = QFormLayout()
        f.setSpacing(6)
        self.mode = QComboBox(); self.mode.setMaxVisibleItems(10)
        self.mode.addItem("A · Pause (зупиняє відео)", PAUSE)
        self.mode.addItem("B · Overlay (поверх відео)", OVERLAY)
        cur_mode = getattr(profile, "auto_mode", default_mode) or default_mode
        self.mode.setCurrentIndex(0 if cur_mode == PAUSE else 1)
        f.addRow("Режим:", self.mode)

        def sp(val, lo=0.0, hi=36000.0):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(1); s.setSingleStep(0.5); s.setValue(val); return s

        clip_len = None
        try:
            if profile.path and os.path.exists(profile.path):
                clip_len = clip_play_length(probe(profile.path).duration, profile.trim_start, profile.trim_end, profile.speed)
        except Exception:
            clip_len = None
        self.clip_len = clip_len                       # None — без обмеження (зображення / невідомо)
        max_ban_dur = clip_len if clip_len is not None else 600.0
        self._max_ban_dur = max_ban_dur
        from ..common import DurationField
        self.lbl_dur_hint = QLabel(""); self.lbl_dur_hint.setObjectName("dim"); self.lbl_dur_hint.hide()
        self.dur_field = DurationField(profile.default_duration, hint_cb=self._dur_hint)
        self.dur_field.set_max(clip_len)
        self.dur_field.setValue(min(profile.default_duration, max_ban_dur))
        self.dur = self.dur_field.spin
        self.start = sp(getattr(profile, "auto_start", 5.0), 0.0, max(0.0, video_duration))
        self.interval = sp(profile.auto_interval, 0.5, 3600.0)

        def chip_row(spinbox, vals):
            box = QWidget(); h = QHBoxLayout(box); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
            h.addWidget(spinbox, 1)
            for v in vals:
                b = QPushButton(f"{v}с"); b.setObjectName("ghost"); b.setFixedWidth(36)
                b.clicked.connect(lambda _=False, val=v, sb=spinbox: sb.setValue(float(val)))
                h.addWidget(b)
            return box

        from PySide6.QtWidgets import QWidget
        f.addRow(f"Тривалість (макс. {max_ban_dur:.1f} с):" if clip_len is not None else "Тривалість, с:", self.dur_field)
        f.addRow("", self.lbl_dur_hint)
        f.addRow("Перша поява на, с:", chip_row(self.start, (0, 3, 5, 10)))
        f.addRow("Повторювати кожні, с:", chip_row(self.interval, (10, 15, 20, 30)))
        self.interval.setToolTip("Від початку однієї появи до початку наступної")
        self.lbl_times = QLabel(""); self.lbl_times.setWordWrap(True)
        f.addRow("", self.lbl_times)
        self.smart_pause = QCheckBox("Розумна пауза (у найближчий проміжок мовлення)")
        self.smart_pause.setToolTip("Поява може стати трохи пізніше таймінгу, але не більш ніж на вказані секунди.\n"
                                    "Вимкніть, щоб плашки ставали точно за таймінгами.")
        self.smart_pause.setChecked(bool(getattr(profile, "auto_smart_pause", True)))
        self.snap_rad = sp(float(getattr(profile, "auto_snap_radius", 1.5)), 0.2, 5.0)
        sp_row = QWidget(); sph = QHBoxLayout(sp_row); sph.setContentsMargins(0, 0, 0, 0); sph.setSpacing(6)
        sph.addWidget(self.smart_pause, 1); sph.addWidget(QLabel("±")); sph.addWidget(self.snap_rad); sph.addWidget(QLabel("с"))
        f.addRow(sp_row)

        self.replace = QCheckBox("Замінити попередні появи цього профілю")
        self.replace.setChecked(bool(getattr(profile, "auto_replace", True)))
        f.addRow(self.replace)
        lay.addLayout(f)

        note = QLabel(f"Ці параметри зберігаються окремо для кожного профілю. "
                      f"Після кінця Pause відео йде щонайменше {pause_video_min():g} с — зайняті таймінги пропускаються. "
                      + (f"В останні {tail_guard():g} с відео Pause не ставиться. " if tail_guard() > pause_video_min() else "") +
                      "Overlay ставиться до самого кінця й обрізається кінцем відео (якщо встигає програтись хоча б третина).")
        note.setWordWrap(True)
        note.setStyleSheet("color:#7b8299; font-size:12px;")
        lay.addWidget(note)

        self.mode.currentIndexChanged.connect(self._update_times)
        for s in (self.dur, self.start, self.interval):
            s.valueChanged.connect(self._update_times)
        self._update_times()

        btns = QHBoxLayout(); btns.setSpacing(6)
        b_full = QPushButton("На всю довжину відео")
        b_full.setObjectName("primary")
        b_one = QPushButton("Лише 1 появу")
        b_can = QPushButton("Скасувати")
        b_full.clicked.connect(lambda: self._done("full"))
        b_one.clicked.connect(lambda: self._done("single"))
        b_can.clicked.connect(self.reject)
        btns.addWidget(b_full, 1); btns.addWidget(b_one); btns.addWidget(b_can)
        lay.addLayout(btns)

    def _dur_hint(self, msg: str):
        self.lbl_dur_hint.setText(msg); self.lbl_dur_hint.show()

    def _update_times(self, *_):
        p = copy.copy(self.profile)
        self._store(p)
        self.lbl_times.setText(planned_times(p, self.video_duration, self.clip_len, self.busy))

    def _done(self, act: str):
        self.action = act
        self._store(self.profile)
        self.profile.auto_smart_pause = self.smart_pause.isChecked()
        self.profile.auto_snap_radius = self.snap_rad.value()
        self.profile.auto_replace = self.replace.isChecked()
        self.accept()

    def _store(self, p):
        p.default_duration = self.dur.value()
        p.auto_start = self.start.value()
        p.auto_interval = self.interval.value()
        p.auto_mode = self.mode.currentData()
