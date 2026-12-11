"""Окреме вікно прев'ю та налаштування плашки (обрізка, швидкість)."""
from ..icons import ico_play
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFormLayout, QDoubleSpinBox, QDialogButtonBox, QHBoxLayout, QPushButton, QVBoxLayout,
                               QLabel)


class BannerEditorDialog(QDialog):
    """Окреме вікно прев'ю та налаштування плашки: обрізання початку/кінця та швидкість."""
    def __init__(self, parent, profile):
        super().__init__(parent)
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QImage, QPixmap
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
        from PySide6.QtWidgets import QSlider, QWidget
        from core.probe import probe
        from ..preview import clip_cache

        self.setWindowTitle(f"Налаштування плашки · {profile.name}")
        self.setMinimumSize(460, 520)
        self.profile = profile
        try:
            self.b_dur = max(0.1, probe(profile.path).duration)
        except Exception:
            self.b_dur = 10.0

        lay = QVBoxLayout(self); lay.setSpacing(8)

        self.preview_lbl = QLabel("Завантаження плашки…")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setMinimumHeight(240)
        self.preview_lbl.setStyleSheet("background:#09090b; border:1px solid #2d2738; border-radius:10px;")
        lay.addWidget(self.preview_lbl, 1)

        self.slider = QSlider(Qt.Orientation.Horizontal); self.slider.setRange(0, 1000)
        lay.addWidget(self.slider)

        tr = QHBoxLayout(); tr.setSpacing(6)
        self.btn_play = QPushButton(); self.btn_play.setIcon(ico_play(False)); self.btn_play.setObjectName("play"); self.btn_play.setFixedSize(32, 32)
        self.lbl_pos = QLabel(f"0.00 / {self.b_dur:.2f} с")
        tr.addWidget(self.btn_play); tr.addWidget(self.lbl_pos); tr.addStretch(1)
        lay.addLayout(tr)

        f = QFormLayout(); f.setSpacing(6)
        self.s_ts = QDoubleSpinBox(); self.s_ts.setRange(0.0, max(0.0, self.b_dur - 0.2)); self.s_ts.setDecimals(2); self.s_ts.setSingleStep(0.1); self.s_ts.setValue(getattr(profile, "trim_start", 0.0))
        self.s_te = QDoubleSpinBox(); self.s_te.setRange(0.0, max(0.0, self.b_dur - 0.2)); self.s_te.setDecimals(2); self.s_te.setSingleStep(0.1); self.s_te.setValue(getattr(profile, "trim_end", 0.0))
        self.s_spd = QDoubleSpinBox(); self.s_spd.setRange(0.25, 3.0); self.s_spd.setDecimals(2); self.s_spd.setSingleStep(0.1); self.s_spd.setValue(getattr(profile, "speed", 1.0))

        def row_with_btn(sb, btn_txt, fn):
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
            h.addWidget(sb, 1)
            b = QPushButton(btn_txt); b.setObjectName("ghost"); b.clicked.connect(fn)
            h.addWidget(b); return w

        f.addRow("Обрізати початок (с):", row_with_btn(self.s_ts, "З повзунка", lambda: self.s_ts.setValue(round(self.player.position() / 1000.0, 2))))
        f.addRow("Обрізати кінець (с):", row_with_btn(self.s_te, "З повзунка", lambda: self.s_te.setValue(round(max(0.0, self.b_dur - self.player.position() / 1000.0), 2))))

        spd_w = QWidget(); sh = QHBoxLayout(spd_w); sh.setContentsMargins(0, 0, 0, 0); sh.setSpacing(4)
        sh.addWidget(self.s_spd, 1)
        for v in (0.75, 1.0, 1.25, 1.5, 2.0):
            b = QPushButton(f"{v}x"); b.setObjectName("ghost"); b.clicked.connect(lambda _=False, val=v: self.s_spd.setValue(val))
            sh.addWidget(b)
        f.addRow("Швидкість плашки:", spd_w)
        lay.addLayout(f)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Зберегти")
        bb.accepted.connect(self._save_accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.player = QMediaPlayer(self); self.audio = QAudioOutput(self); self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(self); self.player.setVideoSink(self.sink); self.player.setLoops(-1)
        self._scrubbing = False
        # Ключ — готові кадри FFmpeg (той самий фільтр, що в експорті), без хромакею в Python
        self._clip = None
        self._clip_req = clip_cache().request(profile.path, profile.key_enabled, profile.key_color,
                                              profile.intensity, profile.shadows, 0)
        self._clip = clip_cache().get(self._clip_req)

        def on_clip_ready(key):
            if key == self._clip_req and self._clip is None:
                self._clip = clip_cache().get(key)
                self.player.setPosition(self.player.position())    # перемалювати поточний кадр
        clip_cache().ready.connect(on_clip_ready)
        self._on_clip_ready = on_clip_ready

        def show_img(img):
            pm = QPixmap.fromImage(img)
            self.preview_lbl.setPixmap(pm.scaled(self.preview_lbl.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))

        def on_frame(frame):
            if not frame.isValid(): return
            t = max(0.0, frame.startTime() / 1e6)
            c = self._clip
            if c is not None and t <= c.duration + 0.05:
                fr = c.frames[c.index_at(t)]
                h, w = fr.shape[0], fr.shape[1]
                show_img(QImage(fr.data, w, h, w * 4, QImage.Format.Format_RGBA8888_Premultiplied).copy())
                return
            if profile.key_enabled and c is None:
                self.preview_lbl.setText("Готую кадри плашки…")
                return
            img = frame.toImage()          # ключ вимкнено або кадр за межами готових кадрів (дуже довга плашка)
            if img.isNull(): return
            if img.width() > 360: img = img.scaledToWidth(360, Qt.TransformationMode.FastTransformation)
            show_img(img)

        def on_pos(ms):
            self.lbl_pos.setText(f"{ms / 1000.0:.2f} / {self.b_dur:.2f} с")
            if not self._scrubbing and self.b_dur > 0:
                self.slider.blockSignals(True)
                self.slider.setValue(int(min(1.0, (ms / 1000.0) / self.b_dur) * 1000))
                self.slider.blockSignals(False)

        def toggle():
            if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.player.pause(); self.btn_play.setIcon(ico_play(False))
            else:
                self.player.setPlaybackRate(self.s_spd.value())
                self.player.play(); self.btn_play.setIcon(ico_play(True))

        self.sink.videoFrameChanged.connect(on_frame)
        self.player.positionChanged.connect(on_pos)
        self.s_spd.valueChanged.connect(lambda v: self.player.setPlaybackRate(v))
        self.btn_play.clicked.connect(toggle)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_scrubbing", True))
        self.slider.sliderMoved.connect(lambda v: self.player.setPosition(int((v / 1000.0) * self.b_dur * 1000)))
        self.slider.sliderReleased.connect(lambda: setattr(self, "_scrubbing", False))

        self.player.setSource(QUrl.fromLocalFile(profile.path))
        self.player.pause()

    def done(self, r):
        try:
            from ..preview import clip_cache
            clip_cache().ready.disconnect(self._on_clip_ready)
        except (RuntimeError, TypeError):
            pass
        super().done(r)

    def _save_accept(self):
        self.player.stop()
        self.profile.trim_start = self.s_ts.value()
        self.profile.trim_end = self.s_te.value()
        self.profile.speed = self.s_spd.value()
        self.accept()

    def reject(self):
        self.player.stop()
        super().reject()
