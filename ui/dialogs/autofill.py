"""Діалог автозаповнення плашки на таймлайні."""
import os
from PySide6.QtWidgets import (QDialog, QFormLayout, QDoubleSpinBox, QComboBox, QCheckBox, QHBoxLayout, QPushButton, QVBoxLayout,
                               QLabel)
from core.models import PAUSE, OVERLAY
from core.probe import probe
from core.timing import clip_play_length, TAIL_GUARD_S


class AutoFillDialog(QDialog):
    """Запит при додаванні плашки на таймлайн: на всю довжину відео (з налаштуваннями профілю) або 1 раз."""
    def __init__(self, parent, profile, video_duration: float, default_mode: str):
        super().__init__(parent)
        self.setWindowTitle(f"Додати плашку · {profile.name}")
        self.setMinimumWidth(400)
        self.profile = profile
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
        self.gap = sp(getattr(profile, "auto_gap_min", 10.0), 0.5, 3600.0)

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
        f.addRow("Пауза між плашками, с:", chip_row(self.gap, (8, 10, 15, 20)))
        f.addRow("Перша поява з, с:", chip_row(self.start, (0, 3, 5, 10)))
        self.smart_pause = QCheckBox("Розумна пауза (потрапляння в проміжки мовлення)")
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
                      f"Pause не ставиться в останні {TAIL_GUARD_S:g} с відео; Overlay — лише якщо доіграє до кінця.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#7b8299; font-size:12px;")
        lay.addWidget(note)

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

    def _done(self, act: str):
        self.action = act
        self.profile.default_duration = self.dur.value()
        self.profile.auto_start = self.start.value()
        self.profile.auto_gap_min = self.gap.value()
        self.profile.auto_gap_max = self.gap.value()
        self.profile.auto_mode = self.mode.currentData()
        self.profile.auto_smart_pause = self.smart_pause.isChecked()
        self.profile.auto_snap_radius = self.snap_rad.value()
        self.profile.auto_replace = self.replace.isChecked()
        self.accept()
