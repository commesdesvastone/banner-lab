"""Вікно «Розміщення плашки» з інтерактивним банером."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QGraphicsPixmapItem
from ..icons import ico_play
import os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QComboBox, QHBoxLayout, QPushButton, QVBoxLayout,
                               QLabel)


class _StandaloneBannerItem(QGraphicsPixmapItem):
    """Інтерактивний банер із кутовими маркерами для окремого вікна прев'ю (до/під час відео)."""
    def __init__(self, dlg):
        super().__init__()
        self.dlg = dlg
        self._dragging = False
        self._resizing = False
        self._press_scene = None
        self._orig_cx, self._orig_cy = 0.5, 0.5
        self._orig_scale = 0.3
        self._orig_dist = 100.0
        self._center_scene = None
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def _hit_corner(self, local_pos) -> int:
        pm = self.pixmap()
        if pm.isNull():
            return -1
        w, h = pm.width(), pm.height()
        pts = [(0, 0), (w, 0), (0, h), (w, h)]
        thresh = 18.0 / max(0.05, self.scale())
        for i, (px, py) in enumerate(pts):
            dx, dy = local_pos.x() - px, local_pos.y() - py
            if dx * dx + dy * dy <= thresh * thresh:
                return i
        return -1

    def boundingRect(self):
        r = super().boundingRect()
        if r.isNull():
            return r
        pad = 14.0 / max(0.05, self.scale())
        return r.adjusted(-pad, -pad, pad, pad)

    def hoverMoveEvent(self, e):
        idx = self._hit_corner(e.pos())
        if idx in (0, 3): self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif idx in (1, 2): self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        else: self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().hoverMoveEvent(e)

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        pm = self.pixmap()
        if pm.isNull():
            return
        from PySide6.QtCore import QRectF, QPointF
        from PySide6.QtGui import QPen, QBrush, QColor
        painter.save()
        sc = max(0.05, self.scale())
        w, h = pm.width(), pm.height()
        pen = QPen(QColor(244, 244, 245, 230), 1.6); pen.setCosmetic(True)
        painter.setPen(pen); painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(0, 0, w, h))
        rad = 7.0 / sc
        bpen = QPen(QColor(24, 24, 27, 230), 1.4); bpen.setCosmetic(True)
        painter.setPen(bpen); painter.setBrush(QBrush(QColor("#f4f4f5")))
        for pt in (QPointF(0, 0), QPointF(w, 0), QPointF(0, h), QPointF(w, h)):
            painter.drawEllipse(pt, rad, rad)
        painter.restore()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            c_idx = self._hit_corner(e.pos())
            if c_idx >= 0:
                import math
                from PySide6.QtCore import QPointF
                pm = self.pixmap()
                self._resizing = True
                self._center_scene = self.mapToScene(QPointF(pm.width() / 2.0, pm.height() / 2.0))
                self._orig_dist = max(8.0, math.hypot(e.scenePos().x() - self._center_scene.x(), e.scenePos().y() - self._center_scene.y()))
                self._orig_scale = self.dlg.prof.scale
                e.accept(); return
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._press_scene = e.scenePos()
            self._orig_cx, self._orig_cy = self.dlg.prof.cx, self.dlg.prof.cy
            e.accept(); return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._resizing and self._center_scene is not None:
            import math
            dist_now = math.hypot(e.scenePos().x() - self._center_scene.x(), e.scenePos().y() - self._center_scene.y())
            self.dlg.prof.scale = max(0.04, min(2.5, self._orig_scale * (dist_now / self._orig_dist)))
            self.dlg._apply_geom()
            e.accept(); return
        if self._dragging and self._press_scene is not None:
            dx = (e.scenePos().x() - self._press_scene.x()) / 1080.0
            dy = (e.scenePos().y() - self._press_scene.y()) / 1920.0
            cx = max(0.0, min(1.0, self._orig_cx + dx))
            cy = max(0.0, min(1.0, self._orig_cy + dy))
            no_snap = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            sx = (not no_snap) and abs(cx - 0.5) < 0.018
            sy = (not no_snap) and abs(cy - 0.5) < 0.018
            if sx: cx = 0.5
            if sy: cy = 0.5
            self.dlg.set_guides(sx, sy)
            self.dlg.prof.cx, self.dlg.prof.cy = cx, cy
            self.dlg._apply_geom()
            e.accept(); return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._resizing = False
        self._dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.dlg.set_guides(False, False)
        e.accept()

    def wheelEvent(self, e):
        self.dlg.prof.scale = max(0.04, min(2.5, self.dlg.prof.scale * (1.06 if e.delta() > 0 else 1 / 1.06)))
        self.dlg._apply_geom()
        e.accept()


class BannerPlacementDialog(QDialog):
    """Окреме вікно для зручного розташування й масштабування банера (навіть без відео), з програванням і повноекранним режимом."""
    def __init__(self, parent, profiles: dict, current_pid: str | None, bg_pixmap=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QGraphicsLineItem, QGraphicsRectItem, QSlider
        from PySide6.QtGui import QPen, QBrush, QColor
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
        from ui.preview import SafeZoneOverlay
        self.setWindowTitle("Прев'ю та позиція банера — BANNER LAB")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowCloseButtonHint)
        self.resize(620, 880)
        self.profiles = profiles
        pids = list(profiles.keys())
        self.pid = current_pid if current_pid in profiles else (pids[0] if pids else None)
        self.prof = profiles[self.pid]
        self._ban_dur = 5.0
        self._scrubbing = False
        self._pm_cache = {}
        self._cur_src = ""

        lay = QVBoxLayout(self); lay.setContentsMargins(12, 10, 12, 12); lay.setSpacing(8)
        top = QHBoxLayout(); top.setSpacing(8)
        self.c_prof = QComboBox()
        for k, pr in profiles.items():
            self.c_prof.addItem(pr.name, k)
        if self.pid:
            self.c_prof.setCurrentIndex(max(0, self.c_prof.findData(self.pid)))
        self.c_prof.currentIndexChanged.connect(self._on_prof_changed)

        self.b_sz = QPushButton("Safe-Zone"); self.b_sz.setObjectName("ghost"); self.b_sz.setCheckable(True)
        self.b_sz.setChecked(True)
        self.b_sz.toggled.connect(lambda on: self.safe_zone.setVisible(on))

        self.lbl_coords = QLabel("")
        self.lbl_coords.setStyleSheet("color:#b8b3c7; font-size:12px; font-weight:600;")

        self.b_full = QPushButton("На весь екран"); self.b_full.setObjectName("ghost"); self.b_full.setCheckable(True)
        self.b_full.toggled.connect(self._toggle_full)

        b_ok = QPushButton("Готово"); b_ok.setObjectName("primary"); b_ok.clicked.connect(self.accept)

        top.addWidget(QLabel("Плашка:")); top.addWidget(self.c_prof)
        top.addWidget(self.b_sz); top.addStretch(1)
        top.addWidget(self.lbl_coords); top.addWidget(self.b_full); top.addWidget(b_ok)
        lay.addLayout(top)

        self.scene = QGraphicsScene(0, 0, 1080, 1920)
        bg = QGraphicsRectItem(0, 0, 1080, 1920)
        bg.setBrush(QBrush(QColor("#110f18"))); bg.setPen(QPen(QColor("#352c44"), 3))
        self.scene.addItem(bg)
        if bg_pixmap is not None and not bg_pixmap.isNull():
            bgp = QGraphicsPixmapItem(bg_pixmap.scaled(1080, 1920, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
            bgp.setZValue(1); bgp.setOpacity(0.55)
            self.scene.addItem(bgp)

        gpen = QPen(QColor("#ff2e63"), 2, Qt.PenStyle.DashLine); gpen.setCosmetic(True)
        self.gv = QGraphicsLineItem(540, 0, 540, 1920); self.gv.setPen(gpen); self.gv.setZValue(40); self.gv.hide()
        self.gh = QGraphicsLineItem(0, 960, 1080, 960); self.gh.setPen(gpen); self.gh.setZValue(40); self.gh.hide()
        self.scene.addItem(self.gv); self.scene.addItem(self.gh)

        self.safe_zone = SafeZoneOverlay(); self.safe_zone.set_size(1080, 1920); self.safe_zone.show()
        self.scene.addItem(self.safe_zone)

        self.ban_item = _StandaloneBannerItem(self); self.ban_item.setZValue(15)
        self.scene.addItem(self.ban_item)

        self.view = QGraphicsView(self.scene)
        self.view.setRenderHints(self.view.renderHints())
        self.view.setStyleSheet("background:#09080d; border:1px solid #262130; border-radius:12px;")
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.view, 1)

        # Панель програвання й перемотування самої плашки
        play_bar = QHBoxLayout(); play_bar.setSpacing(8)
        self.b_play = QPushButton(); self.b_play.setObjectName("play"); self.b_play.setFixedSize(32, 32)
        self.b_play.setIcon(ico_play(False))
        self.b_play.clicked.connect(self._toggle_play)
        self.sl_pos = QSlider(Qt.Orientation.Horizontal); self.sl_pos.setRange(0, 1000)
        self.sl_pos.sliderPressed.connect(lambda: setattr(self, "_scrubbing", True))
        self.sl_pos.sliderMoved.connect(self._on_scrub)
        self.sl_pos.sliderReleased.connect(lambda: (setattr(self, "_scrubbing", False), self._on_scrub(self.sl_pos.value())))
        self.lbl_t = QLabel("0.00 / 0.00 с")
        self.lbl_t.setStyleSheet("color:#b8b3c7; font-size:12px; font-family:'Cascadia Mono','Consolas';")
        play_bar.addWidget(self.b_play); play_bar.addWidget(self.sl_pos, 1); play_bar.addWidget(self.lbl_t)
        from PySide6.QtGui import QKeySequence, QShortcut
        sc_sp = QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self._toggle_play)
        sc_sp.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        for _btn in (self.b_sz, self.b_full, b_ok, self.b_play):
            _btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addLayout(play_bar)

        hint = QLabel("Тягніть банер мишкою · тягніть за кутові кружечки або крутіть коліщатко для розміру · Shift вимикає магніт центру")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color:#8b8798; font-size:11px;")
        lay.addWidget(hint)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self); self.audio.setVolume(0.0)
        self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.player.setLoops(-1)
        self.sink.videoFrameChanged.connect(self._on_video_frame)
        self.player.positionChanged.connect(self._on_pos_changed)

        self._load_banner_source()
        self._apply_geom()

    def _toggle_play(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.b_play.setIcon(ico_play(False))
        else:
            self.player.setPlaybackRate(max(0.25, float(getattr(self.prof, "speed", 1.0))))
            self.player.play()
            self.b_play.setIcon(ico_play(True))

    def _on_scrub(self, v: int):
        ms = int((v / 1000.0) * self._ban_dur * 1000)
        self.player.setPosition(ms)
        self.lbl_t.setText(f"{ms / 1000.0:.2f} / {self._ban_dur:.2f} с")

    def _on_pos_changed(self, ms: int):
        if not self._scrubbing and self._ban_dur > 0:
            self.sl_pos.blockSignals(True)
            self.sl_pos.setValue(min(1000, max(0, int((ms / (self._ban_dur * 1000.0)) * 1000))))
            self.sl_pos.blockSignals(False)
            self.lbl_t.setText(f"{ms / 1000.0:.2f} / {self._ban_dur:.2f} с")

    def _on_video_frame(self, frame):
        import numpy as np
        from PySide6.QtGui import QImage, QPixmap
        from core.chroma import apply_key
        if not frame.isValid():
            return
        pts = max(0, int(frame.startTime() // 33333))
        ai_on = bool(getattr(self.prof, "ai_bg_remove", False) and getattr(self.prof, "ai_cutout_path", "") and os.path.exists(self.prof.ai_cutout_path))
        ckey = (self.pid, pts, ai_on, self.prof.key_enabled, self.prof.key_color, self.prof.intensity, self.prof.shadows)
        if ckey in self._pm_cache:
            old_pm = self.ban_item.pixmap()
            new_pm = self._pm_cache[ckey]
            self.ban_item.setPixmap(new_pm)
            if old_pm.isNull() or old_pm.size() != new_pm.size():
                self._apply_geom()
            return
        img = frame.toImage()
        if img.isNull():
            return
        if img.width() > 280:
            img = img.scaledToWidth(280, Qt.TransformationMode.FastTransformation)
        w, h = img.width(), img.height()
        if ai_on:
            im4 = img.convertToFormat(QImage.Format.Format_RGBA8888)
            bpl = im4.bytesPerLine()
            rgba = np.frombuffer(im4.constBits(), np.uint8, count=h * bpl).reshape(h, bpl)[:, :w * 4].reshape(h, w, 4).copy()
        else:
            im3 = img.convertToFormat(QImage.Format.Format_RGB888)
            bpl = im3.bytesPerLine()
            arr = np.frombuffer(im3.constBits(), np.uint8, count=h * bpl).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3)
            rgba = apply_key(arr, self.prof.key_color, self.prof.intensity, self.prof.shadows) if self.prof.key_enabled                 else np.dstack([arr, np.full((h, w), 255, np.uint8)])
            rgba = np.ascontiguousarray(rgba)
        pm = QPixmap.fromImage(QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy())
        if len(self._pm_cache) < 250:
            self._pm_cache[ckey] = pm
        old_pm = self.ban_item.pixmap()
        self.ban_item.setPixmap(pm)
        if old_pm.isNull() or old_pm.size() != pm.size():
            self._apply_geom()

    def _toggle_full(self, on: bool):
        if on:
            self.showFullScreen()
            self.b_full.setText("Звичайне вікно")
        else:
            self.showNormal()
            self.b_full.setText("На весь екран")
        QTimer.singleShot(40, lambda: self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(20, lambda: self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio))

    def closeEvent(self, e):
        self.player.stop()
        super().closeEvent(e)

    def done(self, r):
        self.player.stop()
        super().done(r)

    def set_guides(self, vx: bool, hy: bool):
        self.gv.setVisible(vx); self.gh.setVisible(hy)

    def _on_prof_changed(self):
        pid = self.c_prof.currentData()
        if pid in self.profiles:
            self.pid = pid
            self.prof = self.profiles[pid]
            self._pm_cache.clear()
            self._load_banner_source()
            self._apply_geom()

    def _load_banner_source(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QImage, QPixmap
        from core.probe import probe
        from core.keycache import grab_keyed_frame
        ai_on = bool(getattr(self.prof, "ai_bg_remove", False) and getattr(self.prof, "ai_cutout_path", "") and os.path.exists(self.prof.ai_cutout_path))
        src = self.prof.ai_cutout_path if ai_on else self.prof.path
        if not src or not os.path.exists(src):
            pm = QPixmap(320, 180); pm.fill(Qt.GlobalColor.darkGray)
            self.ban_item.setPixmap(pm)
            return
        try:
            inf = probe(src)
            self._ban_dur = max(0.2, inf.duration)
        except Exception:
            self._ban_dur = 5.0

        mid_t = round(min(max(0.0, getattr(self.prof, "trim_start", 0.0)) + self._ban_dur * 0.45, max(0.0, self._ban_dur - 0.1)), 2)
        if src != self._cur_src:
            self._cur_src = src
            self.player.pause()
            self.b_play.setIcon(ico_play(False))
            self.player.setSource(QUrl.fromLocalFile(src))
        self.player.setPosition(int(mid_t * 1000))
        self.sl_pos.setValue(int((mid_t / max(0.2, self._ban_dur)) * 1000))
        self.lbl_t.setText(f"{mid_t:.2f} / {self._ban_dur:.2f} с")

        # Одразу підставляємо кадр із середини, щоб до запуску плеєра плашка вже була видна.
        # Кадр і ключ — з core/keycache (той самий фільтр FFmpeg, що в експорті).
        try:
            key = None if ai_on or not self.prof.key_enabled else (self.prof.key_color, self.prof.intensity, self.prof.shadows)
            rgba = grab_keyed_frame(src, mid_t, min(280, max(120, inf.width)), key)
            if rgba is not None:
                th, tw = rgba.shape[:2]
                pm = QPixmap.fromImage(QImage(rgba.data, tw, th, tw * 4, QImage.Format.Format_RGBA8888).copy())
                self.ban_item.setPixmap(pm)
        except Exception:
            pass

    def _apply_geom(self):
        pm = self.ban_item.pixmap()
        if pm.isNull():
            return
        w, h = pm.width(), pm.height()
        self.ban_item.setTransformOriginPoint(w / 2.0, h / 2.0)
        self.ban_item.setScale(1080.0 * self.prof.scale / max(1, w))
        self.ban_item.setRotation(self.prof.rotation)
        self.ban_item.setPos(self.prof.cx * 1080.0 - w / 2.0, self.prof.cy * 1920.0 - h / 2.0)
        self.lbl_coords.setText(f"X: {self.prof.cx * 100:.1f}% · Y: {self.prof.cy * 100:.1f}% · Розмір: {self.prof.scale * 100:.1f}%")
