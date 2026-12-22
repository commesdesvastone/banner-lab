"""Прев'ю: основне відео + шари банерів; ключ плашок рахує FFmpeg тим самим ланцюжком, що й експорт."""
from PySide6.QtCore import Qt, QUrl, QRectF, QPointF, QTimer
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor, QPen, QPainterPath, QBrush
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPixmapItem, QGraphicsView, QWidget
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
import os
import threading
import time
from PySide6.QtCore import QObject, Signal
from core.keycache import get_keyed_clip, clip_key
from core.chroma import banner_width

CLIP_CACHE_BYTES = 700 * 1024 * 1024   # стеля пам'яті для готових кадрів плашок


class ClipCache(QObject):
    """Фоновий генератор кадрів плашок, очищених FFmpeg-хромакеєм (як в експорті).
    Один робочий потік; для кожного файлу береться лише НАЙСВІЖІШИЙ запит (рух слайдера не створює черги)."""
    ready = Signal(object)          # key

    def __init__(self):
        super().__init__()
        self._clips: dict = {}      # key -> KeyedClip (порядок = LRU)
        self._want: dict = {}       # path -> (key, args)
        self._busy_key = None
        self._failed: set = set()   # файл не читається: не запускати FFmpeg на кожному кадрі знову
        self._lock = threading.Lock()
        self._ev = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def get(self, key):
        with self._lock:
            c = self._clips.pop(key, None)
            if c is not None:
                self._clips[key] = c          # оновлюємо LRU
            return c

    def request(self, path, key_on, color, inten, shadows, key_w=0):
        key = clip_key(path, key_on, color, inten, shadows, key_w)
        with self._lock:
            if key in self._clips or self._busy_key == key or key in self._failed:
                return key
            self._want[path] = (key, (path, key_on, color, inten, shadows, key_w))
        self._ev.set()
        return key

    def _loop(self):
        while True:
            self._ev.wait(); self._ev.clear()
            while True:
                with self._lock:
                    if not self._want:
                        break
                    path, (key, args) = next(iter(self._want.items()))
                    del self._want[path]
                    self._busy_key = key
                stale = lambda p=path, k=key: (p in self._want and self._want[p][0] != k)
                clip = get_keyed_clip(*args, cancel=stale)   # диск → або FFmpeg
                with self._lock:
                    self._busy_key = None
                    if clip is None and not stale():
                        self._failed.add(key)
                    if clip is not None:
                        self._clips[key] = clip
                        total = sum(c.nbytes() for c in self._clips.values())
                        while total > CLIP_CACHE_BYTES and len(self._clips) > 1:
                            old = next(iter(self._clips))
                            total -= self._clips.pop(old).nbytes()
                if clip is not None:
                    self.ready.emit(key)


_CLIPS = None


def clip_cache() -> ClipCache:
    global _CLIPS
    if _CLIPS is None:
        _CLIPS = ClipCache()
    return _CLIPS

PREVIEW_W = 320         # оптимальна ширина банера для плавного прев'ю без лагів
SNAP_THRESHOLD = 0.018  # поріг магнітного притягування до центру (1.8% кадру)


class BannerItem(QGraphicsPixmapItem):
    def __init__(self, layer):
        super().__init__()
        self.layer = layer
        self._dragging = False
        self._resizing = False
        self._hovered = False
        self._press_scene = None
        self._wheel_t = -9.0
        self._orig_cx = 0.5
        self._orig_cy = 0.5
        self._orig_scale = 0.3
        self._orig_dist = 100.0
        self._center_scene = QPointF(0, 0)
        self.setShapeMode(QGraphicsPixmapItem.ShapeMode.BoundingRectShape)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def _corner_points(self):
        pm = self.pixmap()
        if pm.isNull():
            return []
        w, h = pm.width(), pm.height()
        return [QPointF(0, 0), QPointF(w, 0), QPointF(0, h), QPointF(w, h)]

    def _hit_corner(self, local_pos) -> int:
        pts = self._corner_points()
        if not pts:
            return -1
        sc = max(0.05, self.scale())
        thresh = 15.0 / sc
        for i, pt in enumerate(pts):
            if (local_pos - pt).manhattanLength() <= thresh * 1.4:
                dx = local_pos.x() - pt.x()
                dy = local_pos.y() - pt.y()
                if dx * dx + dy * dy <= thresh * thresh:
                    return i
        return -1

    def boundingRect(self):
        r = super().boundingRect()
        if r.isNull():
            return r
        pad = 12.0 / max(0.05, self.scale())
        return r.adjusted(-pad, -pad, pad, pad)

    def hoverEnterEvent(self, e):
        self._hovered = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hovered = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        super().hoverLeaveEvent(e)

    def hoverMoveEvent(self, e):
        idx = self._hit_corner(e.pos())
        if idx in (0, 3):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif idx in (1, 2):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().hoverMoveEvent(e)

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        pm = self.pixmap()
        if pm.isNull():
            return
        is_sel = (self.layer.pid in self.layer.ctx.selected_ids) or (self.layer.pid == "ghost")
        if not (self._hovered or self._dragging or self._resizing or is_sel):
            return
        painter.save()
        sc = max(0.05, self.scale())
        w, h = pm.width(), pm.height()
        pen = QPen(QColor(244, 244, 245, 220), 1.5)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(0, 0, w, h))
        rad = 6.0 / sc
        bpen = QPen(QColor(24, 24, 27, 220), 1.3)
        bpen.setCosmetic(True)
        painter.setPen(bpen)
        painter.setBrush(QBrush(QColor("#f4f4f5")))
        for pt in (QPointF(0, 0), QPointF(w, 0), QPointF(0, h), QPointF(w, h)):
            painter.drawEllipse(pt, rad, rad)
        painter.restore()

    def mousePressEvent(self, e):
        ctx, bus = self.layer.ctx, self.layer.bus
        if ctx.eyedrop:
            c = self.layer.pick_color(e.scenePos())
            if c: bus.colorPicked.emit(c)
            e.accept(); return
        if e.button() == Qt.MouseButton.LeftButton:
            bus.undoSnapshotRequested.emit()
            bus.selectRequested.emit(self.layer.pid if self.layer.pid != "ghost" else None)
            c_idx = self._hit_corner(e.pos())
            if c_idx >= 0:
                import math
                self._resizing = True
                self._center_scene = self.mapToScene(self.transformOriginPoint())
                self._orig_dist = max(8.0, math.hypot(e.scenePos().x() - self._center_scene.x(), e.scenePos().y() - self._center_scene.y()))
                W, _ = ctx.video_size()
                self._orig_scale = max(0.04, self.scale() * self.layer.full_size()[0] / max(1, W))
                e.accept()
                return
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._press_scene = e.scenePos()
            self._orig_cx, self._orig_cy = ctx.current_item_pos(self.layer.pid)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._resizing:
            import math
            dist_now = math.hypot(e.scenePos().x() - self._center_scene.x(), e.scenePos().y() - self._center_scene.y())
            new_sc = max(0.04, min(3.0, self._orig_scale * (dist_now / self._orig_dist)))
            self.layer.bus.itemScaled.emit(self.layer.pid, new_sc)
            self.layer.apply_geometry(force=True)
            e.accept()
            return
        if self._dragging and self._press_scene is not None:
            W, H = self.layer.ctx.video_size()
            dx = (e.scenePos().x() - self._press_scene.x()) / max(1, W)
            dy = (e.scenePos().y() - self._press_scene.y()) / max(1, H)
            cx = max(0.0, min(1.0, self._orig_cx + dx))
            cy = max(0.0, min(1.0, self._orig_cy + dy))
            no_snap = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            snap_x = (not no_snap) and (abs(cx - 0.5) < SNAP_THRESHOLD)
            snap_y = (not no_snap) and (abs(cy - 0.5) < SNAP_THRESHOLD)
            if snap_x: cx = 0.5
            if snap_y: cy = 0.5
            self.layer.bus.centerGuidesChanged.emit(snap_x, snap_y)
            self.layer.bus.itemMoved.emit(self.layer.pid, cx, cy)
            self.layer.apply_geometry(force=True)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._resizing:
            self._resizing = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.layer.bus.itemMoveFinished.emit(self.layer.pid)
            e.accept()
            return
        if self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.layer.bus.centerGuidesChanged.emit(False, False)
            self.layer.bus.itemMoveFinished.emit(self.layer.pid)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):
        W, _ = self.layer.ctx.video_size(); pm = self.pixmap()
        if pm.isNull(): return
        now = time.monotonic()                     # одне прокручування — один крок Ctrl+Z
        if self.layer.pid != "ghost" and now - self._wheel_t > 0.7:
            self.layer.bus.undoSnapshotRequested.emit()
        self._wheel_t = now
        cur = self.scale() * self.layer.full_size()[0] / W
        self.layer.bus.itemScaled.emit(self.layer.pid, max(0.02, min(3.0, cur * (1.06 if e.delta() > 0 else 1 / 1.06))))
        e.accept()


class _StillBus(QObject):
    """Один довгоживучий об'єкт для кадрів із фонових потоків: шар може бути знищений, поки FFmpeg рахує,
    а сигнал не можна слати через уже видалений QObject (на CI це падіння процесу)."""
    ready = Signal(object, object, object)       # (id шару, підпис, кадр RGBA або None)


_STILL_BUS: _StillBus | None = None


def still_bus() -> _StillBus:
    global _STILL_BUS
    if _STILL_BUS is None:
        _STILL_BUS = _StillBus()
    return _STILL_BUS


class BannerLayer:
    def __init__(self, ctx, bus, pid):
        """ctx: ui.editor_api.EditorContext (читання стану), bus: EditorBus (дії користувача)."""
        self.ctx, self.bus, self.pid, self.path, self.last = ctx, bus, pid, None, None
        self.raw_rgb = None; self.visible = False; self.last_op = -1.0; self.last_local = -9.0
        self._last_t = 0.0
        self._still_pm: dict[tuple, QPixmap] = {}     # окремі кадри FFmpeg (підпис → pixmap)
        self._still_want = None; self._still_busy = False; self._disposed = False
        self._still_bad: set[tuple] = set()           # кадри, які FFmpeg не зміг віддати: не питати знову
        still_bus().ready.connect(self._on_still_any)
        self.clip = None; self.clip_key = None
        self._want_key = None        # ключ кадрів для поточних налаштувань (можуть ще готуватись)
        self._clip_pm: dict[int, QPixmap] = {}
        self._geom = None            # (full_w, full_h, off_x, off_y) у пікселях поточного pixmap
        self.player = QMediaPlayer(); self.audio = QAudioOutput(); self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(); self.player.setVideoSink(self.sink)   # без зациклення: поява не довша за кліп
        self.sink.videoFrameChanged.connect(self.on_frame)
        self.item = BannerItem(self); self.item.setZValue(10); self.item.hide()
        ctx.scene.addItem(self.item)
        clip_cache().ready.connect(self._on_clip_ready)

    # --- готові кадри від FFmpeg (основний шлях) ---
    def _profile(self):
        pl = self.ctx.placement_by_id(self.pid)
        return self.ctx.profile_of(pl.profile_id) if pl else None

    def _clip_source(self, prof):
        return prof.path, prof.key_enabled

    def key_width(self) -> int:
        """Ширина плашки в пікселях експорту: на ній FFmpeg рахує ключ (як в експорті)."""
        pl = self.ctx.placement_by_id(self.pid)
        prof = self.ctx.profile_of(pl.profile_id) if pl else None
        if not pl or not prof:
            return 0
        return banner_width(self.ctx.video_size()[0], pl.resolved(prof)["scale"])

    def ensure_clip(self):
        """Просить кадри для поточних налаштувань ключа; True — є що показати.
        Поки нові кадри готуються у фоні, показуємо попередні того ж файлу (без зависань і без numpy)."""
        prof = self._profile()
        if not prof or not prof.path or not os.path.exists(prof.path):
            return False
        src, key_on = self._clip_source(prof)
        key = clip_cache().request(src, key_on, prof.key_color, prof.intensity, prof.shadows, self.key_width())
        self._want_key = key
        if key != self.clip_key:
            c = clip_cache().get(key)
            if c is not None:
                self.clip, self.clip_key = c, key; self._clip_pm.clear()
            elif self.clip is None or not self.clip_key or self.clip_key[0] != key[0]:
                return False
        return self.clip is not None

    def _on_clip_ready(self, key):
        try:
            c = clip_cache().get(key) if key == self._want_key else None
            if c is not None:
                self.clip, self.clip_key = c, key
                self._clip_pm.clear()
                if self.visible:
                    self.render()
        except RuntimeError:
            pass   # шар уже знищено

    def _use_clip(self) -> bool:
        if self.ctx.eyedrop or not self.ensure_clip():
            return False
        # кліп покриває лише перші секунди файлу; далі — звичайний шлях
        return self._last_t <= self.clip.duration + 0.05

    def _show_clip_frame(self, t: float):
        c = self.clip
        idx = c.index_at(t)
        pm = self._clip_pm.get(idx)
        if pm is None:
            fr = c.frames[idx]
            h, w = fr.shape[0], fr.shape[1]
            pm = QPixmap.fromImage(QImage(fr.data, w, h, w * 4, QImage.Format.Format_RGBA8888_Premultiplied).copy())
            if len(self._clip_pm) < 400:
                self._clip_pm[idx] = pm
        self._geom = (c.full_w, c.full_h, c.off_x, c.off_y)
        self.item.setPixmap(pm)
        self.apply_geometry()

    @property
    def file_time(self) -> float:
        """Секунда у файлі плашки, яку зараз показує шар."""
        return self._last_t

    def full_size(self):
        if self._geom:
            return self._geom[0], self._geom[1]
        pm = self.item.pixmap()
        return (pm.width() or 1), (pm.height() or 1)

    def set_source(self, path):
        if path != self.path:
            self.path, self.last, self.last_local = path, None, -9.0
            self._still_pm.clear(); self._still_bad.clear()
            self.player.setSource(QUrl.fromLocalFile(path)); self.player.pause()

    def on_frame(self, frame):
        if not frame.isValid(): return
        if not self.visible and (self.last is not None or self.clip is not None or not self.item.pixmap().isNull()):
            return
        t = max(0.0, frame.startTime() / 1e6)
        self._last_t = t
        if self._use_clip():
            self._show_clip_frame(t)     # без toImage() і без numpy на головному потоці
            return
        prof = self._profile()
        if prof and prof.key_enabled and not self.ctx.eyedrop:
            self._request_still(prof)    # кадр поза готовими кадрами — теж ключ FFmpeg, як в експорті
            return
        img = frame.toImage()
        if img.isNull(): return
        if img.width() > PREVIEW_W:
            img = img.scaledToWidth(PREVIEW_W, Qt.TransformationMode.FastTransformation)
        self.last = img
        self.render()

    def render(self):
        if self._use_clip():
            self._show_clip_frame(self._last_t)
            return
        prof = self._profile()
        if not prof: return
        if prof.key_enabled and not self.ctx.eyedrop:
            self._request_still(prof)
            return
        if self.last is None:
            # беремо один кадр із плеєра
            self.player.setPosition(self.player.position())
            return
        # Піпетка (потрібні справжні кольори) або ключ вимкнено: кадр як є, без хромакею
        import numpy as np                 # лениво: старт програми не чекає numpy
        img = self.last.convertToFormat(QImage.Format.Format_RGB888)
        w, h, bpl = img.width(), img.height(), img.bytesPerLine()
        self.raw_rgb = np.frombuffer(img.constBits(), np.uint8, count=h * bpl).reshape(h, bpl)[:, :w * 3] \
            .reshape(h, w, 3).copy()
        self._geom = None
        self.item.setPixmap(QPixmap.fromImage(img.copy()))
        self.apply_geometry()

    # --- окремий кадр FFmpeg: перший показ (поки кадри готуються) і плашки, довші за кадри кешу ---
    def _request_still(self, prof):
        """Кадр у секунді self._last_t тим самим ланцюжком, що й експорт (`core.keycache.key_still`), у фоні.
        Один запит за раз; поки він рахується, новіші кадри лише позначаються й беруться наступними."""
        sig = (prof.path, round(self._last_t, 2), prof.key_enabled, prof.key_color.upper(), int(prof.intensity),
               int(prof.shadows), self.key_width() or 360)
        self._still_want = sig
        pm = self._still_pm.get(sig)
        if pm is not None:
            self._set_still(pm)
            return
        if self._still_busy or sig in self._still_bad:
            return
        self._still_busy = True

        bus, token = still_bus(), id(self)

        def work(s=sig):
            from core.keycache import key_still
            try:
                arr = key_still(s[0], s[1], *s[2:])
            except Exception:
                arr = None
            try:
                bus.ready.emit(token, s, arr)
            except RuntimeError:
                pass                        # програма вже закривається
        threading.Thread(target=work, daemon=True).start()

    def _on_still_any(self, token, sig, arr):
        if token == id(self) and not self._disposed:
            self._on_still(sig, arr)

    def _on_still(self, sig, arr):
        self._still_busy = False
        if arr is not None:
            h, w = arr.shape[0], arr.shape[1]
            pm = QPixmap.fromImage(QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy())
            if len(self._still_pm) >= 60:
                self._still_pm.pop(next(iter(self._still_pm)))
            self._still_pm[sig] = pm
        else:
            self._still_bad.add(sig)
        if self._still_want is None or self.ctx.eyedrop or self._use_clip():
            return
        if sig == self._still_want:
            if arr is not None:
                self._set_still(self._still_pm[sig])
        else:
            prof = self._profile()          # за час рахунку плеєр пішов далі — беремо найсвіжіший кадр
            if prof and prof.key_enabled:
                self._request_still(prof)

    def _set_still(self, pm):
        self._geom = None
        self.item.setPixmap(pm)
        self.apply_geometry()

    def apply_geometry(self, force: bool = False, y_offset_frac: float = 0.0):
        if self.item._dragging and not force:
            return
        pm = self.item.pixmap()
        if pm.isNull(): return
        p = self.ctx.placement_by_id(self.pid)
        prof = self.ctx.profile_of(p.profile_id) if p else None
        if not prof: return
        r = p.resolved(prof); W, H = self.ctx.video_size()
        fw, fh, ox, oy = self._geom if self._geom else (pm.width(), pm.height(), 0, 0)
        # центр ПОВНОЇ плашки в координатах обрізаного pixmap — навколо нього масштаб і поворот
        org = QPointF(fw / 2 - ox, fh / 2 - oy)
        self.item.setTransformOriginPoint(org)
        self.item.setScale(W * r["scale"] / fw); self.item.setRotation(r["rotation"])
        self.item.setPos(r["cx"] * W - org.x(), (r["cy"] + y_offset_frac) * H - org.y())

    def pick_color(self, scene_pos):
        if self.raw_rgb is None: return None
        pt = self.item.mapFromScene(scene_pos); x, y = int(pt.x()), int(pt.y())
        h, w, _ = self.raw_rgb.shape
        if not (0 <= x < w and 0 <= y < h): return None
        r, g, b = (int(v) for v in self.raw_rgb[y, x]); return f"#{r:02X}{g:02X}{b:02X}"

    # --- відтворення ---
    def show(self, opacity=1.0):
        if not self.visible:
            self.item.show(); self.visible = True
            if self.last is not None and self.item.pixmap().isNull():
                self.render()
        if abs(opacity - self.last_op) > 0.01: self.item.setOpacity(opacity); self.last_op = opacity

    def hide(self):
        if self.visible: self.item.hide(); self.visible = False; self.last_op = -1.0
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState: self.player.pause()

    def play(self, local_t, audio, trim_start=0.0, speed=1.0):
        self.audio.setMuted(not audio)
        if abs(self.player.playbackRate() - speed) > 0.01:
            self.player.setPlaybackRate(max(0.25, min(4.0, speed)))
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self.player.setPosition(self._clip_pos_ms(local_t, trim_start, speed)); self.player.play()

    def seek_still(self, local_t, trim_start=0.0, speed=1.0):
        self.audio.setMuted(True)
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState: self.player.pause()
        if abs(local_t - self.last_local) > 0.04:
            self.last_local = local_t
            self.player.setPosition(self._clip_pos_ms(local_t, trim_start, speed))

    def _clip_pos_ms(self, local_t, trim_start, speed) -> int:
        """Позиція у файлі плашки; без зациклення — як в експорті (останній кадр, а не початок)."""
        pos = int((trim_start + local_t * speed) * 1000)
        dur = self.player.duration()
        return min(pos, dur - 1) if dur > 0 else pos

    def dispose(self):
        self._disposed = True
        self._still_pm.clear(); self._clip_pm.clear(); self.clip = None
        try: clip_cache().ready.disconnect(self._on_clip_ready)
        except (RuntimeError, TypeError): pass
        try: still_bus().ready.disconnect(self._on_still_any)
        except (RuntimeError, TypeError): pass
        self.player.stop(); self.ctx.scene.removeItem(self.item)


class PreviewView(QGraphicsView):
    """Прев'ю 9:16. Не знає про головне вікно: про клік і перетягування файлів повідомляє сигналами.
    Сигнали drag* передають сам QDragEnterEvent/QDropEvent — обробник приймає його синхронно."""
    backgroundClicked = Signal()          # клік ЛКМ не по плашці (play/pause)
    dragEntered = Signal(object)          # QDragEnterEvent / QDragMoveEvent
    dragLeft = Signal()
    dropped = Signal(object)              # QDropEvent
    navKey = Signal(object)               # QKeyEvent: стрілки — покадрово (MainWindow.nav_key)

    def __init__(self, scene):
        super().__init__(scene)
        self.setAcceptDrops(True)
        self.setBackgroundBrush(QColor("#09090b")); self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        try:
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
            self.setViewport(QOpenGLWidget())
            self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        except Exception:
            self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setOptimizationFlags(QGraphicsView.OptimizationFlag.DontSavePainterState | QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def banner_at(self, pos) -> bool:
        """Чи є під точкою видима плашка (навіть якщо зверху лежить безпечна зона, напрямні, затемнення)."""
        return any(isinstance(it, BannerItem) and it.isVisible() for it in self.items(pos))

    def mousePressEvent(self, e):
        on_banner = self.banner_at(e.pos())
        super().mousePressEvent(e)
        grab = self.scene().mouseGrabberItem() if self.scene() is not None else None
        if on_banner or isinstance(grab, BannerItem):
            return                     # клік / перетягування плашки лише вибирає й рухає її — без play/pause
        if e.button() == Qt.MouseButton.LeftButton:
            self.backgroundClicked.emit()

    def keyPressEvent(self, e):
        self.navKey.emit(e)               # інакше стрілки «з'їдає» прокрутка QGraphicsView

    def dragEnterEvent(self, e):
        self.dragEntered.emit(e)

    def dragMoveEvent(self, e):
        self.dragEntered.emit(e)

    def dragLeaveEvent(self, e):
        self.dragLeft.emit()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        self.dropped.emit(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.sceneRect().isEmpty(): self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


class SafeZoneOverlay(QGraphicsItem):
    """Органічна сітка безпечних зон TikTok / Reels із гладким програмним згладжуванням (без перетину ліній)."""
    def __init__(self):
        super().__init__()
        self._w, self._h = 1080.0, 1920.0
        self._cache: QPixmap | None = None
        self.setZValue(45)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def set_size(self, w: float, h: float):
        w, h = max(1.0, float(w)), max(1.0, float(h))
        if abs(w - self._w) < 0.5 and abs(h - self._h) < 0.5 and self._cache is not None:
            return
        self.prepareGeometryChange()
        self._w, self._h = w, h
        self._cache = None
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self._w, self._h)

    def _build_cache(self) -> QPixmap:
        # Рендеримо у 2x буфер через програмний QPainter, щоб іконки були ідеально гладкі навіть у QOpenGLWidget
        cw, ch = 720, int(round(720 * (self._h / max(1.0, self._w))))
        ch = max(120, min(1600, ch))
        img = QImage(cw, ch, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        g = QPainter(img)
        g.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)

        W, H = float(cw), float(ch)
        top_h = H * 0.11
        bot_y = H * 0.79
        right_x = W * 0.84
        right_top = H * 0.45
        left_x = W * 0.055

        # 1. М'яке тонування небезпечних зон
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(QColor(255, 46, 99, 28))
        g.drawRect(QRectF(0, 0, W, top_h))
        g.drawRect(QRectF(0, bot_y, W, H - bot_y))
        g.drawRect(QRectF(right_x, right_top, W - right_x, bot_y - right_top))
        g.drawRect(QRectF(0, top_h, left_x, bot_y - top_h))

        # 2. Єдиний акуратний пунктирний контур безпечної зони (без дублювання та перетину різних ліній)
        safe_path = QPainterPath()
        safe_path.moveTo(left_x, top_h)
        safe_path.lineTo(W, top_h)
        safe_path.moveTo(left_x, top_h)
        safe_path.lineTo(left_x, bot_y)
        safe_path.lineTo(right_x, bot_y)
        safe_path.lineTo(right_x, right_top)
        safe_path.lineTo(W, right_top)

        border = QPen(QColor(255, 75, 120, 155), 1.6, Qt.PenStyle.DashLine)
        border.setDashPattern([6, 5])
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.setPen(border)
        g.drawPath(safe_path)

        # 3. Гладкі векторні іконки (TikTok / FB Reels)
        ico_col = QColor(255, 255, 255, 175)
        ico_pen = QPen(ico_col, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        cx = W * 0.92
        r = W * 0.026

        # Верх: < та пошук
        g.setPen(ico_pen); g.setBrush(Qt.BrushStyle.NoBrush)
        ty = H * 0.072
        g.drawPolyline([QPointF(W * 0.075, ty - r * 0.52), QPointF(W * 0.055, ty), QPointF(W * 0.075, ty + r * 0.52)])
        g.drawEllipse(QPointF(W * 0.92, ty), r * 0.52, r * 0.52)
        g.drawLine(QPointF(W * 0.92 + r * 0.38, ty + r * 0.38), QPointF(W * 0.92 + r * 0.80, ty + r * 0.80))

        # Права колонка: Аватар
        ay = H * 0.495
        g.setBrush(QBrush(QColor(255, 255, 255, 42)))
        g.setPen(ico_pen)
        g.drawEllipse(QPointF(cx, ay), r * 1.12, r * 1.12)

        # Серце
        hy = H * 0.575
        hp = QPainterPath()
        hp.moveTo(cx, hy + r * 0.82)
        hp.cubicTo(cx - r * 1.32, hy + r * 0.05, cx - r * 0.92, hy - r * 0.92, cx, hy - r * 0.28)
        hp.cubicTo(cx + r * 0.92, hy - r * 0.92, cx + r * 1.32, hy + r * 0.05, cx, hy + r * 0.82)
        g.setBrush(QBrush(ico_col)); g.setPen(Qt.PenStyle.NoPen)
        g.drawPath(hp)

        # Коментар
        cy = H * 0.655
        cp = QPainterPath()
        cp.addRoundedRect(QRectF(cx - r * 0.88, cy - r * 0.70, r * 1.76, r * 1.30), r * 0.45, r * 0.45)
        cp.moveTo(cx - r * 0.35, cy + r * 0.58)
        cp.lineTo(cx - r * 0.62, cy + r * 0.95)
        cp.lineTo(cx + r * 0.05, cy + r * 0.58)
        g.drawPath(cp)

        # Закладка
        by = H * 0.735
        bp = QPainterPath()
        bp.moveTo(cx - r * 0.62, by - r * 0.82)
        bp.lineTo(cx + r * 0.62, by - r * 0.82)
        bp.lineTo(cx + r * 0.62, by + r * 0.82)
        bp.lineTo(cx, by + r * 0.32)
        bp.lineTo(cx - r * 0.62, by + r * 0.82)
        bp.closeSubpath()
        g.drawPath(bp)

        # Поділитись
        sy = H * 0.815
        sp = QPainterPath()
        sp.moveTo(cx + r * 0.88, sy)
        sp.lineTo(cx + r * 0.10, sy - r * 0.68)
        sp.lineTo(cx + r * 0.10, sy - r * 0.24)
        sp.quadTo(cx - r * 0.82, sy - r * 0.18, cx - r * 0.88, sy + r * 0.62)
        sp.quadTo(cx - r * 0.42, sy + r * 0.14, cx + r * 0.10, sy + r * 0.20)
        sp.lineTo(cx + r * 0.10, sy + r * 0.68)
        sp.closeSubpath()
        g.drawPath(sp)

        # Нижній блок (аватар + опис)
        g.setBrush(QBrush(QColor(255, 255, 255, 45)))
        g.drawEllipse(QPointF(W * 0.075, H * 0.835), r * 0.92, r * 0.92)
        g.drawRoundedRect(QRectF(W * 0.125, H * 0.824, W * 0.36, H * 0.017), 6, 6)
        g.setBrush(QBrush(QColor(255, 255, 255, 30)))
        g.drawRoundedRect(QRectF(W * 0.05, H * 0.875, W * 0.56, H * 0.014), 5, 5)
        g.drawRoundedRect(QRectF(W * 0.05, H * 0.900, W * 0.40, H * 0.014), 5, 5)

        g.end()
        return QPixmap.fromImage(img)

    def paint(self, g: QPainter, option, widget=None):
        if self._cache is None:
            self._cache = self._build_cache()
        g.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        g.drawPixmap(QRectF(0, 0, self._w, self._h), self._cache, QRectF(self._cache.rect()))


class KeyCheckOverlay(QWidget):
    """«Перевірка ключа»: плашка в 100% розміру експорту (1 піксель експорту = 1 піксель екрана)
    на контрастній шахівниці пурпурний/чорний — залишки зеленого й ореол краю видно одразу.
    Кадр рахує FFmpeg тим самим ланцюжком, що й експорт (`core.keycache.key_still`), у фоновому потоці.
    `source()` повертає (path, t_файлу, key_on, color, intensity, shadows, key_w) або None."""
    ready = Signal(object, object)        # (підпис запиту, кадр RGBA або None)

    CELL = 12

    def __init__(self, parent, source):
        super().__init__(parent)
        self._source = source
        self._sig = None                   # підпис показаного/запитаного кадру
        self._busy = False
        self._img: QImage | None = None
        self.ready.connect(self._on_ready)
        self._timer = QTimer(self); self._timer.setInterval(200); self._timer.timeout.connect(self._poll)
        self.hide()

    def set_on(self, on: bool):
        self.setVisible(on)
        if on:
            self.raise_()
            self._sig = None; self._poll(); self._timer.start()
        else:
            self._timer.stop(); self._img = None

    def _poll(self):
        if self._busy:
            return
        src = self._source()
        if src is None:
            if self._img is not None or self._sig is not None:
                self._img = None; self._sig = None; self.update()
            return
        path, t, *rest = src
        sig = (path, round(t, 2), *rest)
        if sig == self._sig:
            return
        self._sig = sig; self._busy = True; self.update()

        def work(s=sig, args=(path, t, *rest)):
            from core.keycache import key_still
            try:
                arr = key_still(*args)
            except Exception:
                arr = None
            self.ready.emit(s, arr)
        threading.Thread(target=work, daemon=True).start()

    def _on_ready(self, sig, arr):
        self._busy = False
        if sig != self._sig:
            return
        if arr is not None:
            h, w = arr.shape[0], arr.shape[1]
            self._img = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        else:
            self._img = None
        self.update()

    def paintEvent(self, e):
        g = QPainter(self)
        c = self.CELL
        g.fillRect(self.rect(), QColor("#000000"))
        mag = QColor("#FF00FF")
        for y in range(0, self.height(), c):
            for x in range((y // c) % 2 * c, self.width(), 2 * c):
                g.fillRect(x, y, c, c, mag)
        if self._img is not None:
            dpr = self.devicePixelRatioF() or 1.0
            iw, ih = self._img.width() / dpr, self._img.height() / dpr     # 1:1 у фізичних пікселях екрана
            g.drawImage(QRectF((self.width() - iw) / 2, (self.height() - ih) / 2, iw, ih), self._img)
        g.fillRect(0, 0, self.width(), 24, QColor(0, 0, 0, 170))
        g.setPen(QColor("#ffffff"))
        if self._img is not None:
            txt = f"Перевірка ключа · 100% · {self._img.width()}×{self._img.height()} px (як в експорті)"
        elif self._busy:
            txt = "Перевірка ключа · готую кадр…"
        else:
            txt = "Перевірка ключа · виберіть плашку з файлом"
        if self._busy and self._img is not None:
            txt += " · оновлюю…"
        g.drawText(QRectF(8, 0, self.width() - 16, 24), int(Qt.AlignmentFlag.AlignVCenter), txt)
        g.end()
