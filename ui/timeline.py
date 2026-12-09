"""Timeline: сучасний таймлайн із плавним скрабінгом та магнітним притягуванням країв плашок і відео."""
from PySide6.QtCore import Qt, Signal, QRectF, QRect, QPointF
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QLinearGradient, QPolygonF, QPixmap, QPainterPath
from PySide6.QtWidgets import QWidget, QMenu
from core.models import PAUSE
from core.timing import latest_start, overlaps, tail_guard_start

LEFT, EDGE = 84, 7          # LEFT: колонка з назвами доріжок (Відео / Pause / Overlay)
C_PAUSE = (QColor("#ff4777"), QColor("#d91b4c"))
C_OVER = (QColor("#3d8fd1"), QColor("#2a6fa8"))
C_SEL = QColor("#ffffff")


def fmt_time(t: float) -> str:
    t = max(0.0, t); m = int(t // 60)
    return f"{m:02d}:{t - m * 60:05.2f}"


class TimelineWidget(QWidget):
    seekRequested = Signal(float)
    scrubFinished = Signal(float)
    selectionChanged = Signal(object)      # id | None
    edited = Signal(str)                   # live-зміна появи
    editFinished = Signal()
    deleteRequested = Signal(str)
    duplicateRequested = Signal(str)
    videoRemoveRequested = Signal()
    copyRequested = Signal(str)
    pasteRequested = Signal()
    clearAllRequested = Signal()
    selectAllRequested = Signal()          # ПКМ → «Вибрати всі»
    clearAllVideosRequested = Signal()     # ПКМ → «Видалити на всіх відео» (пачка)
    undoSnapshotRequested = Signal()       # перед перетягуванням появи — знімок для Ctrl+Z
    multiSelectRequested = Signal(list, object)   # ids, головна: Ctrl/Shift+клік, рамка
    hintRequested = Signal(str)            # пояснення в рядку стану (напр. чому перетягування скасовано)

    def __init__(self, ctx):
        """ctx: ui.editor_api.EditorContext — лише читання стану; дії йдуть сигналами."""
        super().__init__()
        self.ctx, self.pps, self.playhead, self.drag = ctx, 40.0, 0.0, None
        self._scrubbing = False
        self._compact = False
        self._snap_t = None
        self._strip = None           # QPixmap: смуга кадрів відео
        self._band = None            # рамка вибору: dict(p0, p1, base, active)
        self._apply_metrics()
        self.setMouseTracking(True)

    def _apply_metrics(self):
        if self._compact:
            self.ruler, self.video_y, self.video_h, self.lane_y, self.lane_h, self.gap = 16, 18, 20, 42, 18, 3
        else:
            self.ruler, self.video_y, self.video_h, self.lane_y, self.lane_h, self.gap = 22, 26, 28, 60, 26, 4
        self.setMinimumHeight(self.lane_y + 2 * (self.lane_h + self.gap) + 8)

    def set_compact(self, on: bool):
        if self._compact == on:
            return
        self._compact = on
        self._apply_metrics()
        self.refresh()

    # --- геометрія ---
    @property
    def duration(self): return self.ctx.info.duration if self.ctx.info else 60.0
    def x_of(self, t): return LEFT + t * self.pps
    def t_of(self, x): return max(0.0, (x - LEFT) / self.pps)

    def layout_lanes(self):
        sig = tuple((p.id, p.start, p.duration) for p in self.ctx.project.placements)
        if getattr(self, "_sig", None) == sig: return self._lanes
        self._sig, self._lanes = sig, self._compute_lanes()
        return self._lanes

    def _compute_lanes(self):
        """Окремі доріжки за режимом: спершу Pause, під ними Overlay (у межах режиму — пакування без перекриттів)."""
        res, base = [], 0
        self._lane_titles = {}
        for mode_is_pause in (True, False):
            lanes_end = []
            items = sorted((p for p in self.ctx.project.placements if (p.mode == PAUSE) == mode_is_pause), key=lambda p: p.start)
            for p in items:
                for i, e in enumerate(lanes_end):
                    if e <= p.start + 1e-6:
                        lanes_end[i] = p.start + p.duration; res.append((p, base + i)); break
                else:
                    lanes_end.append(p.start + p.duration); res.append((p, base + len(lanes_end) - 1))
            if items or mode_is_pause:
                self._lane_titles[base] = "Pause" if mode_is_pause else "Overlay"
            base += max(1, len(lanes_end)) if items or mode_is_pause else 0
        return res

    def rect_of(self, p, lane):
        w = max(12.0, p.duration * self.pps)
        return QRectF(self.x_of(p.start), self.lane_y + lane * (self.lane_h + self.gap), w, self.lane_h)

    def set_strip(self, png_path):
        """Смуга кадрів для доріжки відео (None — прибрати)."""
        pm = QPixmap(png_path) if png_path else None
        self._strip = pm if (pm is not None and not pm.isNull()) else None
        self.update()

    def refresh(self):
        lanes = max([l for _, l in self.layout_lanes()] + [1]) + 1
        h = self.lane_y + lanes * (self.lane_h + self.gap) + 8
        self.setMinimumSize(int(LEFT + (self.duration + 30) * self.pps), h)
        self.update()

    def set_playhead(self, t):
        if abs(t - self.playhead) < 1e-4: return
        old = self.x_of(self.playhead); self.playhead = t; new = self.x_of(t)
        self.update(QRect(int(old) - 12, 0, 24, self.height()))
        self.update(QRect(int(new) - 12, 0, 24, self.height()))

    def fit(self, width):
        self.pps = max(4.0, (width - 2 * LEFT - 40) / max(1.0, self.duration)); self.refresh()

    # --- магнітне притягування країв ---
    def _snap_targets(self, exclude_id: str) -> list[float]:
        targets = [0.0, self.duration, self.playhead]
        for o in self.ctx.project.placements:
            if o.id == exclude_id:
                continue
            targets.append(o.start)
            targets.append(o.start + o.duration)
        return targets

    def _snap_point(self, t: float, targets: list[float]) -> tuple[float, float | None]:
        tol = 9.0 / max(4.0, self.pps)
        best_t, best_d = t, tol
        snapped = None
        for trg in targets:
            d = abs(t - trg)
            if d < best_d:
                best_d = d
                best_t = trg
                snapped = trg
        return best_t, snapped

    def _scrub_snap(self, raw_t: float, modifiers) -> float:
        t = max(0.0, min(raw_t, self.duration))
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            self._snap_t = None
            return t
        targets = [0.0, self.duration]
        for o in self.ctx.project.placements:
            targets.append(o.start)
            targets.append(o.start + o.duration)
        snapped_t, sn = self._snap_point(t, targets)
        self._snap_t = sn
        return max(0.0, min(snapped_t, self.duration))

    # --- малювання ---
    def paintEvent(self, ev):
        g = QPainter(self); g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.fillRect(ev.rect(), QColor("#0e0e12"))
        # смуги доріжок
        for i in range(max(2, int((self.height() - self.lane_y) // (self.lane_h + self.gap)))):
            y = self.lane_y + i * (self.lane_h + self.gap) - 1
            g.fillRect(0, y, self.width(), self.lane_h + self.gap, QColor("#131318") if i % 2 == 0 else QColor("#101014"))
        g.setFont(QFont("Segoe UI", 8)); g.setPen(QColor("#5b6173"))
        step = next((s for s in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if s * self.pps >= 80), 600)
        t = 0.0
        while t <= self.duration + 30:
            x = self.x_of(t)
            if -50 < x - ev.rect().left() < ev.rect().width() + 100:
                g.setPen(QColor("#232734"))
                g.drawLine(int(x), self.ruler - 5, int(x), self.ruler)
                g.setPen(QColor("#697085"))
                g.drawText(int(x) + 4, 12, fmt_time(t))
            t += step

        # відео-доріжка
        vr = QRectF(self.x_of(0), self.video_y, self.duration * self.pps, self.video_h)
        gr = QLinearGradient(vr.topLeft(), vr.bottomLeft()); gr.setColorAt(0, QColor("#20212a")); gr.setColorAt(1, QColor("#171820"))
        g.setBrush(gr); g.setPen(QPen(QColor("#30323f"), 1)); g.drawRoundedRect(vr, 7, 7)
        if self._strip is not None and self.ctx.info:
            clip = QPainterPath(); clip.addRoundedRect(vr, 7, 7)
            g.save(); g.setClipPath(clip); g.setOpacity(0.55)
            g.drawPixmap(vr, self._strip, QRectF(self._strip.rect()))
            g.setOpacity(1.0)
            shade = QLinearGradient(vr.topLeft(), vr.topRight())
            shade.setColorAt(0, QColor(14, 14, 18, 230)); shade.setColorAt(0.35, QColor(14, 14, 18, 60)); shade.setColorAt(1, QColor(14, 14, 18, 0))
            g.fillRect(vr, shade); g.restore()
        g.setPen(QColor("#d4dcff")); name = self.ctx.project.video_path.replace("\\", "/").split("/")[-1] or "Перетягніть відео сюди або натисніть «Відео»"
        g.drawText(vr.adjusted(10, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)

        # колонка з назвами доріжок (прилипає до лівого краю видимої області)
        # видима ліва межа (у прокрутці), а не межа області перемальовування: під час відтворення перемальовується
        # лише смужка біля playhead — раніше там з'являлись «привиди» підпису «Відео»
        lx = self.visibleRegion().boundingRect().left()
        g.fillRect(QRectF(lx, self.ruler, LEFT - 6, self.height() - self.ruler), QColor("#0e0e12"))
        g.setPen(QColor("#8a8597")); g.setFont(QFont("Segoe UI", 8))
        g.drawText(QRectF(lx + 8, self.video_y, LEFT - 14, self.video_h), Qt.AlignmentFlag.AlignVCenter, "Відео")
        self.layout_lanes()
        for lane, title in getattr(self, "_lane_titles", {}).items():
            ly = self.lane_y + lane * (self.lane_h + self.gap)
            g.drawText(QRectF(lx + 8, ly, LEFT - 14, self.lane_h), Qt.AlignmentFlag.AlignVCenter, title)

        # банери
        self._sel_ids = set(self.ctx.selected_ids) | ({self.ctx.selected_id} if self.ctx.selected_id else set())
        for p, lane in self.layout_lanes():
            r = self.rect_of(p, lane)
            if not r.intersects(QRectF(ev.rect())): continue
            prof = self.ctx.profile_of(p.profile_id); c = C_PAUSE if p.mode == PAUSE else C_OVER
            gr = QLinearGradient(r.topLeft(), r.bottomLeft()); gr.setColorAt(0, c[0]); gr.setColorAt(1, c[1])
            sel = p.id in self._sel_ids
            g.setBrush(gr); g.setPen(QPen(C_SEL, 2) if sel else Qt.PenStyle.NoPen); g.drawRoundedRect(r, 7, 7)
            g.setPen(QColor("#08090c"))
            g.drawText(r.adjusted(8, 0, -5, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       (prof.name if prof else "?"))

        # рамка вибору
        if self._band and self._band["active"]:
            br = QRectF(self._band["p0"], self._band["p1"]).normalized()
            g.setPen(QPen(QColor("#ff5c85"), 1, Qt.PenStyle.DashLine)); g.setBrush(QColor(255, 46, 99, 40))
            g.drawRect(br)

        # лінія магніту країв
        if self._snap_t is not None:
            sx = self.x_of(self._snap_t)
            pen = QPen(QColor("#ff2e63"), 1.5, Qt.PenStyle.DashLine)
            g.setPen(pen)
            g.drawLine(int(sx), 0, int(sx), self.height())

        # playhead
        x = self.x_of(self.playhead)
        g.setPen(QPen(QColor("#ffffff"), 2)); g.drawLine(int(x), 8, int(x), self.height())
        g.setBrush(QColor("#ffffff")); g.setPen(Qt.PenStyle.NoPen)
        g.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 10)]))

    # --- миша ---
    def _near_playhead(self, pos) -> bool:
        return abs(pos.x() - self.x_of(self.playhead)) <= 8 and pos.y() <= self.video_y + self.video_h

    def hit(self, pos):
        for p, lane in reversed(self.layout_lanes()):
            r = self.rect_of(p, lane)
            if r.contains(pos):
                zone = "l" if pos.x() - r.left() < EDGE else "r" if r.right() - pos.x() < EDGE else "move"
                return p, zone
        return None, None

    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() == Qt.MouseButton.RightButton:
            p, _ = self.hit(pos)
            if p:
                self.selectionChanged.emit(p.id)
                m = QMenu(self)
                ac = m.addAction("Копіювати (Ctrl+C)")
                a1 = m.addAction("Дублювати")
                a2 = m.addAction("Видалити цю появу  (Delete)")
                m.addSeparator()
                a_sel = m.addAction("Вибрати всі  (Ctrl+A)")
                a_all = m.addAction("Видалити всі плашки на цьому відео")
                a_vids = m.addAction(f"Видалити на всіх відео ({self.ctx.queue_len})") if self.ctx.queue_len > 1 else None
                act = m.exec(e.globalPosition().toPoint())
                if act is not None and act == a_sel: self.selectAllRequested.emit()
                if act is not None and act == a_vids: self.clearAllVideosRequested.emit()
                if act == ac: self.copyRequested.emit(p.id)
                elif act == a1: self.duplicateRequested.emit(p.id)
                elif act == a2: self.deleteRequested.emit(p.id)
                elif act == a_all: self.clearAllRequested.emit()
            elif self.ctx.info and self.video_y <= pos.y() <= self.video_y + self.video_h:
                m = QMenu(self); a_rem = m.addAction("Закрити відео (у пачці — прибрати з черги)")
                if m.exec(e.globalPosition().toPoint()) == a_rem:
                    self.videoRemoveRequested.emit()
            else:
                m = QMenu(self)
                ap = m.addAction("Вставити плашку сюди (Ctrl+V)")
                ap.setEnabled(self.ctx.has_clipboard())
                a_sel = m.addAction("Вибрати всі  (Ctrl+A)")
                a_sel.setEnabled(bool(self.ctx.project.placements))
                m.addSeparator()
                a_all = m.addAction("Видалити всі плашки на цьому відео")
                a_all.setEnabled(bool(self.ctx.project.placements))
                a_vids = m.addAction(f"Видалити на всіх відео ({self.ctx.queue_len})") if self.ctx.queue_len > 1 else None
                act = m.exec(e.globalPosition().toPoint())
                if act is not None and act == a_sel: self.selectAllRequested.emit()
                if act is not None and act == a_vids: self.clearAllVideosRequested.emit()
                if act == ap:
                    t = self._scrub_snap(self.t_of(pos.x()), e.modifiers())
                    self.seekRequested.emit(t)
                    self.pasteRequested.emit()
                elif act == a_all:
                    self.clearAllRequested.emit()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._near_playhead(pos):
            self._scrubbing = True
            t = self._scrub_snap(self.t_of(pos.x()), e.modifiers())
            self.set_playhead(t); self.seekRequested.emit(t); self.update()
            return
        p, zone = self.hit(pos)
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        cur = list(self.ctx.selected_ids)
        if p and ctrl:                       # Ctrl+клік — додати/прибрати з вибору
            ids = [i for i in cur if i != p.id] if p.id in cur else cur + [p.id]
            self.multiSelectRequested.emit(ids, p.id if p.id in ids else (ids[0] if ids else None))
            return
        if p and shift and self.ctx.selected_id:   # Shift+клік — усі появи між головною і цією (за часом)
            a = self.ctx.placement_by_id(self.ctx.selected_id)
            if a is not None:
                lo, hi = sorted((a.start, p.start))
                ids = [x.id for x in self.ctx.project.placements if lo - 1e-6 <= x.start <= hi + 1e-6]
                self.multiSelectRequested.emit(ids, p.id)
                return
        if p:
            self.undoSnapshotRequested.emit()
            group = {}
            if p.id in cur and len(cur) > 1 and zone == "move":     # тягнемо всі вибрані разом
                group = {i: (q.start, q.duration, q.mode) for i in cur
                         if (q := self.ctx.placement_by_id(i)) is not None}
                self.multiSelectRequested.emit(cur, p.id)
            else:
                self.selectionChanged.emit(p.id)
            self.drag = dict(id=p.id, zone=zone, x0=pos.x(), start=p.start, dur=p.duration, group=group)
        elif pos.y() >= self.lane_y - self.gap:        # порожнє місце на доріжках плашок — рамка вибору
            if not ctrl:
                self.selectionChanged.emit(None)
            self._band = dict(p0=pos, p1=pos, base=cur if ctrl else [], active=False)
            t = self._scrub_snap(self.t_of(pos.x()), mods)
            self.set_playhead(t); self.seekRequested.emit(t); self.update()
        else:
            self.selectionChanged.emit(None)
            self._scrubbing = True
            t = self._scrub_snap(self.t_of(pos.x()), mods)
            self.set_playhead(t); self.seekRequested.emit(t); self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._scrubbing:
            t = self._scrub_snap(self.t_of(pos.x()), e.modifiers())
            self.set_playhead(t)
            self.seekRequested.emit(t)
            self.update()
            return
        if self._band is not None:
            b = self._band; b["p1"] = pos
            if not b["active"] and (pos - b["p0"]).manhattanLength() >= 4:
                b["active"] = True
            if b["active"]:
                self.update()
            return
        if self.drag:
            p = self.ctx.placement_by_id(self.drag["id"]); d = self.drag
            dt = (pos.x() - d["x0"]) / self.pps
            no_snap = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            targets = [] if no_snap else self._snap_targets(p.id)
            self._snap_t = None

            if d["zone"] == "move":
                raw_s = max(0.0, d["start"] + dt)
                if targets:
                    s1, sn1 = self._snap_point(raw_s, targets)
                    s2, sn2 = self._snap_point(raw_s + d["dur"], targets)
                    if sn1 is not None and (sn2 is None or abs(raw_s - sn1) <= abs((raw_s + d["dur"]) - sn2)):
                        raw_s = s1; self._snap_t = sn1
                    elif sn2 is not None:
                        raw_s = max(0.0, s2 - d["dur"]); self._snap_t = sn2
                if self.ctx.info:               # Pause — не в захисний хвіст; Overlay — доіграє до кінця відео
                    raw_s = min(raw_s, latest_start(d["dur"], p.mode, self.ctx.info.duration))
                if d.get("group"):              # усі вибрані зсуваються на той самий час у межах правил
                    delta = raw_s - d["start"]
                    lo = max(-s0 for s0, _, _ in d["group"].values())
                    hi = min((latest_start(du, mo, self.ctx.info.duration) - s0 if self.ctx.info else 1e9)
                             for s0, du, mo in d["group"].values())
                    delta = max(lo, min(hi, delta))
                    for gid, (s0, _du, _mo) in d["group"].items():
                        q = self.ctx.placement_by_id(gid)
                        if q is not None:
                            q.start = round(max(0.0, s0 + delta), 2)
                    self.edited.emit(p.id); self.update(); return
                p.start = round(raw_s, 2)
            elif d["zone"] == "r":
                raw_e = max(d["start"] + 0.1, d["start"] + d["dur"] + dt)
                if targets:
                    raw_e, self._snap_t = self._snap_point(raw_e, targets)
                    raw_e = max(d["start"] + 0.1, raw_e)
                if self.ctx.info and p.mode != PAUSE:     # Overlay не довший за решту відео
                    raw_e = min(raw_e, max(d["start"] + 0.1, self.ctx.info.duration))
                elif self.ctx.info:                       # Pause закінчується до захисного хвоста
                    raw_e = min(raw_e, max(d["start"] + 0.1, tail_guard_start(self.ctx.info.duration)))
                p.duration = round(raw_e - d["start"], 2)
            else:
                end = d["start"] + d["dur"]
                raw_s = min(max(0.0, d["start"] + dt), end - 0.1)
                if targets:
                    raw_s, self._snap_t = self._snap_point(raw_s, targets)
                    raw_s = min(max(0.0, raw_s), end - 0.1)
                p.start, p.duration = round(raw_s, 2), round(end - raw_s, 2)

            self.edited.emit(p.id); self.update(); return
        if self._near_playhead(pos):
            self.setCursor(Qt.CursorShape.SplitHCursor); return
        p, zone = self.hit(pos)
        self.setCursor(Qt.CursorShape.SizeHorCursor if zone in ("l", "r") else
                       Qt.CursorShape.OpenHandCursor if p else Qt.CursorShape.ArrowCursor)

    def band_ids(self, rect: QRectF) -> list:
        return [p.id for p, lane in self.layout_lanes() if self.rect_of(p, lane).intersects(rect)]

    def mouseReleaseEvent(self, e):
        if self._band is not None:
            b, self._band = self._band, None
            if b["active"]:
                ids = b["base"] + [i for i in self.band_ids(QRectF(b["p0"], b["p1"]).normalized()) if i not in b["base"]]
                self.multiSelectRequested.emit(ids, ids[0] if ids else None)
            self.update()
            return
        if self._scrubbing:
            self._scrubbing = False
            t = self._scrub_snap(self.t_of(e.position().x()), e.modifiers())
            self._snap_t = None
            self.set_playhead(t)
            self.scrubFinished.emit(t)
            self.update()
            return
        if self.drag:
            d, self.drag = self.drag, None
            self._snap_t = None
            if d.get("group") and abs(e.position().x() - d["x0"]) < 2:
                # клік без перетягування по одній із вибраних — лишити вибраною лише її
                self.multiSelectRequested.emit([d["id"]], d["id"])
            self._undo_pause_overlap(d)
            self.refresh(); self.editFinished.emit()

    def _undo_pause_overlap(self, d: dict):
        """Pause не накладаються: якщо перетягнута / розтягнута Pause налізла на іншу — повертаємо як було."""
        group = d.get("group") or {d["id"]: (d["start"], d["dur"], None)}
        moved = [q for q in (self.ctx.placement_by_id(i) for i in group) if q is not None]
        others = [(q.start, q.duration) for q in self.ctx.project.placements
                  if q.mode == PAUSE and q.id not in group]
        if not any(q.mode == PAUSE and overlaps(q.start, q.duration, others) for q in moved):
            return
        for q in moved:
            s0, du, _mo = group[q.id]
            q.start = s0
            if q.id == d["id"]:
                q.duration = d["dur"]
            elif du is not None:
                q.duration = du
        self.hintRequested.emit("Pause не може накладатися на іншу Pause — повернуто на місце")

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.pps = min(400.0, max(4.0, self.pps * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
            self.refresh(); e.accept()
        else:
            e.ignore()
