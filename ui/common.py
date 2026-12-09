"""Спільне для модулів головного вікна: константи, дрібні хелпери, віджети."""
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal, QMimeData, QPoint, QPointF, QRectF, QObject, QEvent
from PySide6.QtGui import QColor, QFont, QPen, QPainter, QValidator, QDrag
from PySide6.QtWidgets import (QApplication, QWidget, QHBoxLayout, QListWidget, QPushButton, QDoubleSpinBox,
                               QLabel, QSizePolicy, QStyle, QStyledItemDelegate)


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv"}
VIDEO_FILTER = "Відео (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv);;Усі файли (*)"
GHOST = "ghost"
BANNER_MIME = "application/x-bannerlab-profile"   # перетягування картки плашки з бібліотеки на прев'ю


def parse_time(text: str):
    """'12.5', '12,5', '1:23', '01:23.45', '1:02:03' -> секунди (або None)."""
    t = text.strip().replace(",", ".").replace(" ", "")
    if not t: return None
    try:
        parts = [float(x) for x in t.split(":")]
    except ValueError:
        return None
    if len(parts) > 3 or any(x < 0 for x in parts): return None
    sec = 0.0
    for x in parts: sec = sec * 60 + x
    return sec


def spin(lo, hi, step=1.0, dec=2, suffix=""):
    s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec); s.setSuffix(suffix); return s


class ElideLabel(QLabel):
    """Підпис в один рядок: не переноситься й не розширює панель, довгий текст закінчується «…»
    (повний — у підказці)."""

    def __init__(self, text=""):
        QLabel.__init__(self)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text):
        self._full = text or ""
        self.setToolTip(self._full)
        self._elide()

    def text(self):
        return self._full

    def resizeEvent(self, e):
        QLabel.resizeEvent(self, e); self._elide()

    def _elide(self):
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(self.width(), 10)))


class ClampSpin(QDoubleSpinBox):
    """Числове поле, яке не відкидає занадто велике значення, а виправляє його на максимум.
    Плашка 8.1 с, користувач вводить 9 → після Enter / виходу з поля стоїть 8.1 і летить сигнал `clamped`."""
    clamped = Signal(float)          # новий (максимальний) рівень після виправлення

    def __init__(self, lo=0.0, hi=36000.0, step=0.5, dec=2, suffix=""):
        super().__init__()
        self.setRange(lo, hi); self.setSingleStep(step); self.setDecimals(dec); self.setSuffix(suffix)
        self._over: float | None = None
        self.editingFinished.connect(self._finish)

    def _parse(self, text: str) -> float | None:
        t = text
        if self.suffix() and t.endswith(self.suffix()):
            t = t[: -len(self.suffix())]
        t = t.strip().replace(" ", "")
        v, ok = self.locale().toDouble(t)
        if not ok:
            try: v, ok = float(t.replace(",", ".")), True
            except ValueError: return None
        return v

    def validate(self, text, pos):
        res = super().validate(text, pos)
        state = res[0] if isinstance(res, tuple) else res
        if state != QValidator.State.Acceptable:
            v = self._parse(text)
            if v is not None and v > self.maximum():
                self._over = v
                return (QValidator.State.Acceptable, text, pos)
        return res

    def valueFromText(self, text):
        v = self._parse(text)
        if v is None:
            return super().valueFromText(text)
        if v > self.maximum():
            self._over = v
            return self.maximum()
        return v

    def _finish(self):
        if self._over is not None:
            self._over = None
            self.setValue(self.maximum())       # оновити текст у полі
            self.clamped.emit(self.maximum())


class ProfileListWidget(QListWidget):
    """Список профілів із прямим Drag & Drop банерів і контекстним меню ПКМ.
    ЛКМ: клік вибирає картку, як і раніше; затиснута ЛКМ + рух далі за startDragDistance — перетягування
    картки на прев'ю (BANNER_MIME = id профілю). ПКМ — лише меню."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setAcceptDrops(True)
        self._drag_pos: QPoint | None = None
        self._drag_item = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.position().toPoint(); self._drag_item = self.itemAt(self._drag_pos)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (self._drag_pos is not None and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position().toPoint() - self._drag_pos).manhattanLength() >= QApplication.startDragDistance()):
            it, self._drag_pos = self._drag_item, None
            pid = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
            if pid and pid in self.win.library.profiles:
                self.start_banner_drag(it, pid)
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = None
        super().mouseReleaseEvent(e)

    def start_banner_drag(self, item, pid: str):
        md = QMimeData(); md.setData(BANNER_MIME, pid.encode("utf-8"))
        drag = QDrag(self); drag.setMimeData(md)
        pm = item.icon().pixmap(self.iconSize())
        if not pm.isNull():
            drag.setPixmap(pm); drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
        drag.exec(Qt.DropAction.CopyAction)
        if getattr(self.win, "drop_overlay", None): self.win.drop_overlay.stop()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            for u in e.mimeData().urls():
                if Path(u.toLocalFile()).suffix.lower() in VIDEO_EXTS:
                    if getattr(self.win, "drop_overlay", None): self.win.drop_overlay.stop()
                    e.acceptProposedAction(); return
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction(); return
        super().dragMoveEvent(e)

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if Path(u.toLocalFile()).suffix.lower() in VIDEO_EXTS]
        if files:
            self.win.add_profiles_from_paths(files)
            e.acceptProposedAction()
            return
        super().dropEvent(e)



QUEUE_ICON = (18, 32)        # мініатюра в рядку черги
QUEUE_ROW_H = 40


class _QueueDelegate(QStyledItemDelegate):
    """Рядок черги в один рядок: мініатюра, назва (скорочена посередині), справа дрібно й сіро — «N плашок».
    Текст елемента лишається «назва, новий рядок, підпис» (його читають тести й скрінрідер)."""
    def sizeHint(self, opt, idx):
        sz = super().sizeHint(opt, idx); sz.setHeight(QUEUE_ROW_H); return sz

    def paint(self, g, opt, idx):
        name, _, sub = (idx.data(Qt.ItemDataRole.DisplayRole) or "").partition("\n")
        r = opt.rect.adjusted(2, 1, -2, -1)
        sel = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        g.save(); g.setRenderHint(QPainter.RenderHint.Antialiasing)
        if sel or hover:
            g.setPen(QPen(QColor("#3a2f45"), 1) if sel else Qt.PenStyle.NoPen)
            g.setBrush(QColor("#1d1a26" if sel else "#17151e")); g.drawRoundedRect(QRectF(r), 7, 7)
        x = r.left() + 6
        ico = idx.data(Qt.ItemDataRole.DecorationRole)
        if ico is not None:
            w, h = QUEUE_ICON
            ico.paint(g, x, r.top() + (r.height() - h) // 2, w, h)
            x += w + 8
        base = opt.widget.font() if opt.widget is not None else opt.font   # шрифт зі стилю списку
        g.setFont(base); fm = g.fontMetrics()
        right = r.right() - 8
        if sub and not hover:                    # під курсором там × (QueueListWidget.paintEvent)
            f = QFont(base); f.setPointSizeF(max(7.0, base.pointSizeF() - 1.5)); g.setFont(f)
            sw = g.fontMetrics().horizontalAdvance(sub)
            g.setPen(QColor("#6f6a7d")); g.drawText(QRectF(right - sw, r.top(), sw, r.height()),
                                                    int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), sub)
            right -= sw + 8
            g.setFont(base)
        elif hover:
            right -= QueueListWidget.X_SIZE + 10
        g.setPen(QColor("#ffffff" if sel else "#d6d3e0"))
        g.drawText(QRectF(x, r.top(), max(0, right - x), r.height()), int(Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(name, Qt.TextElideMode.ElideMiddle, max(0, int(right - x))))
        g.restore()


class QueueListWidget(QListWidget):
    """Черга відео: × на рядку під курсором прибирає відео з черги (remove_requested(row)).
    Клік по решті рядка — як і раніше, перехід до відео."""
    remove_requested = Signal(int)
    X_SIZE = 18

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self._hover = -1
        self.setItemDelegate(_QueueDelegate(self))

    def x_rect(self, row: int) -> QRectF:
        it = self.item(row)
        if it is None:
            return QRectF()
        r = self.visualItemRect(it)
        s = self.X_SIZE
        return QRectF(r.right() - s - 6, r.top() + (r.height() - s) / 2, s, s)

    def mouseMoveEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        row = self.row(it) if it is not None else -1
        if row != self._hover:
            self._hover = row; self.viewport().update()
        over_x = row >= 0 and self.x_rect(row).contains(e.position())
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over_x else Qt.CursorShape.ArrowCursor)
        self.setToolTip("Прибрати з черги (Delete)" if over_x else (it.toolTip() if it is not None else ""))
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover = -1; self.viewport().update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        if it is not None and e.button() == Qt.MouseButton.LeftButton and self.x_rect(self.row(it)).contains(e.position()):
            self.remove_requested.emit(self.row(it))
            return
        super().mousePressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._hover < 0 or self._hover >= self.count():
            return
        r = self.x_rect(self._hover)
        g = QPainter(self.viewport()); g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setPen(Qt.PenStyle.NoPen); g.setBrush(QColor("#2a2433")); g.drawEllipse(r)
        g.setPen(QPen(QColor("#ff5c85"), 1.6))
        m = r.adjusted(5.5, 5.5, -5.5, -5.5)
        g.drawLine(m.topLeft(), m.bottomRight()); g.drawLine(m.topRight(), m.bottomLeft())
        g.end()


class VideoDropOverlay(QWidget):
    """Сучасна пульсуюча анімація зони скидання відео поверх 9:16 екрана."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._phase = 0.0
        self._count = 1
        self._banner: tuple[QRectF, str] | None = None   # перетягування плашки: (рамка в координатах оверлея, підпис)
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def start(self, count: int = 1):
        self._count = max(1, count); self._banner = None
        if not self.isVisible():
            self._phase = 0.0
            self.show()
            self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def start_banner(self, rect: QRectF, caption: str):
        """Підсвітка скидання плашки: без темної підкладки (видно кадр), рамка там, де стане плашка."""
        self._banner = (QRectF(rect), caption)
        if not self.isVisible():
            self._phase = 0.0
            self.show()
            self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self):
        self._banner = None
        if self._timer.isActive():
            self._timer.stop()
        if self.isVisible():
            self.hide()

    def _tick(self):
        from PySide6.QtGui import QCursor
        win = self.window()
        if win and not win.rect().contains(win.mapFromGlobal(QCursor.pos())):
            self.stop()
            return
        self._phase += 0.14
        self.update()

    def paintEvent(self, _):
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if w < 40 or h < 40:
            return
        if self._banner is not None:
            self._paint_banner(p, w, h)
            return

        # Темна напівпрозора підкладка
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(12, 10, 18, 215))
        p.drawRoundedRect(QRectF(0, 0, w, h), 12, 12)

        pulse = 0.5 + 0.5 * math.sin(self._phase)
        # Пульсуюча пунктирна рамка
        margin = 14
        pen = QPen(QColor(255, 46, 99, int(135 + 110 * pulse)), 2.2, Qt.PenStyle.DashLine)
        pen.setDashPattern([7, 6])
        pen.setDashOffset(-self._phase * 2.5)
        p.setPen(pen)
        p.setBrush(QColor(255, 46, 99, int(14 + 16 * pulse)))
        p.drawRoundedRect(QRectF(margin, margin, w - margin * 2, h - margin * 2), 14, 14)

        # Центральна іконка з легким левітуванням
        cx, cy = w / 2.0, h / 2.0 - 18.0 + 4.5 * math.sin(self._phase * 1.2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 46, 99, int(40 + 45 * pulse)))
        p.drawEllipse(QPointF(cx, cy), 34 + 4 * pulse, 34 + 4 * pulse)
        p.setBrush(QColor("#ff2e63"))
        p.drawEllipse(QPointF(cx, cy), 25, 25)

        # Стрілка завантаження всередині кола
        ipen = QPen(QColor("#ffffff"), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(ipen)
        p.drawLine(QPointF(cx, cy - 9), QPointF(cx, cy + 7))
        p.drawPolyline([QPointF(cx - 6.5, cy + 1), QPointF(cx, cy + 7.5), QPointF(cx + 6.5, cy + 1)])
        p.drawLine(QPointF(cx - 8, cy + 11), QPointF(cx + 8, cy + 11))

        # Текст-заклик
        p.setPen(QColor("#ffffff"))
        f1 = p.font(); f1.setPointSize(11); f1.setBold(True); p.setFont(f1)
        title = "Відпустіть відео сюди" if self._count == 1 else f"Відпустіть пачку ({self._count} відео)"
        p.drawText(QRectF(20, cy + 38, w - 40, 26), Qt.AlignmentFlag.AlignCenter, title)

        p.setPen(QColor("#9c95ad"))
        f2 = p.font(); f2.setPointSize(9); f2.setBold(False); p.setFont(f2)
        p.drawText(QRectF(20, cy + 62, w - 40, 22), Qt.AlignmentFlag.AlignCenter, "Готово до монтажу 9:16")



    def _paint_banner(self, p: QPainter, w: int, h: int):
        import math
        rect, caption = self._banner  # type: ignore[misc]
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        pen = QPen(QColor(255, 46, 99, int(150 + 100 * pulse)), 2.0, Qt.PenStyle.DashLine)
        pen.setDashPattern([7, 6]); pen.setDashOffset(-self._phase * 2.5)
        p.setPen(pen); p.setBrush(QColor(255, 46, 99, int(10 + 10 * pulse)))
        p.drawRoundedRect(QRectF(6, 6, w - 12, h - 12), 12, 12)          # уся зона скидання
        p.setPen(QPen(QColor("#ff2e63"), 2.0)); p.setBrush(QColor(255, 46, 99, 46))
        p.drawRoundedRect(rect, 6, 6)                                      # де стане плашка
        c = rect.center()
        p.setPen(QPen(QColor("#ffffff"), 1.6))
        p.drawLine(QPointF(c.x() - 7, c.y()), QPointF(c.x() + 7, c.y())); p.drawLine(QPointF(c.x(), c.y() - 7), QPointF(c.x(), c.y() + 7))
        f = p.font(); f.setPointSize(9); f.setBold(True); p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(caption) + 22
        pill = QRectF((w - tw) / 2, 14, tw, 26)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(12, 10, 18, 225)); p.drawRoundedRect(pill, 13, 13)
        p.setPen(QColor("#ffffff")); p.drawText(pill, Qt.AlignmentFlag.AlignCenter, caption)


class TimeSpin(QDoubleSpinBox):
    """Поле часу у форматі таймкоду 00:12.40 (приймає також «12.4», «1:02», «1:02:03»)."""
    def __init__(self, lo=0.0, hi=36000.0, step=0.1):
        super().__init__()
        self.setRange(lo, hi); self.setSingleStep(step); self.setDecimals(2)
        self.setObjectName("timecode")

    def textFromValue(self, v):
        v = max(0.0, float(v)); m = int(v // 60)
        return f"{m:02d}:{v - m * 60:05.2f}"

    def valueFromText(self, text):
        t = parse_time(text)
        return float(t) if t is not None else self.value()

    def validate(self, text, pos):
        from PySide6.QtGui import QValidator
        if not text.strip():
            return (QValidator.State.Intermediate, text, pos)
        ok = parse_time(text) is not None or all(ch in "0123456789:.," for ch in text)
        return (QValidator.State.Acceptable if parse_time(text) is not None else
                QValidator.State.Intermediate if ok else QValidator.State.Invalid, text, pos)


_SB_QSS = ("QScrollBar:vertical {{ background:transparent; width:6px; margin:0; }} "
           "QScrollBar::handle:vertical {{ background:{}; border-radius:3px; min-height:28px; }} "
           "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page "
           "{{ background:transparent; width:0; height:0; }}")


class _AutoHideSB(QObject):
    """Тонкий вертикальний скролбар без доріжки: повзунок видно лише, коли миша над списком."""

    def __init__(self, view):
        super().__init__(view); self.sb = view.verticalScrollBar(); self.set_hot(False)

    def set_hot(self, hot: bool):
        self.sb.setStyleSheet(_SB_QSS.format("#3a3347" if hot else "transparent"))

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.Enter:
            self.set_hot(True)
        elif t == QEvent.Type.Leave:
            self.set_hot(False)
        return False


def autohide_scrollbar(view):
    """Вертикальний скролбар списку — лише коли потрібен, тонкий, проявляється при наведенні."""
    view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    f = _AutoHideSB(view); view.installEventFilter(f); view._autohide_sb = f
    return f


def segmented(options, on_pick, obj="seg"):
    """Ряд кнопок-перемикачів (одна вибрана). options: [(текст, значення)]. Повертає (widget, set_value)."""
    w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
    btns = []
    for text, val in options:
        b = QPushButton(text); b.setCheckable(True); b.setObjectName(obj)
        b.clicked.connect(lambda _=False, v=val: on_pick(v))
        h.addWidget(b); btns.append((b, val))
    def set_value(v):
        for b, val in btns:
            b.setChecked(val == v)
    return w, set_value


class DurationField(QWidget):
    """Тривалість появи з обмеженням довжиною кліпу плашки (плашка не зациклюється):
    поле (завеликі значення виправляються на максимум), пресети, «Макс» і повзунок.
    set_max(None) — зображення / невідома довжина: без обмеження, «Макс» і повзунок сховані."""
    SLIDER_MIN = 1.0

    def __init__(self, value: float = 5.0, presets=(3, 5, 6, 8), decimals: int = 1, suffix: str = " с",
                 hint_cb=None, embed_spin: bool = True):
        super().__init__()
        from PySide6.QtWidgets import QSlider, QVBoxLayout
        self.hint_cb = hint_cb                 # куди показати підказку (рядок стану тощо)
        self.max_len: float | None = None
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(4)
        row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(4)
        self.spin = ClampSpin(0.2, 36000.0, 0.5, decimals, suffix); self.spin.setValue(value)
        if embed_spin:                         # інакше поле ставить сам виклик (напр. у сітку інспектора)
            row.addWidget(self.spin, 1)
        else:
            row.addStretch(1)
        self.presets: list[tuple[float, QPushButton]] = []
        for p in presets:
            b = QPushButton(f"{p:g}с"); b.setObjectName("ghost"); b.setFixedWidth(36)
            b.clicked.connect(lambda _=False, val=float(p): self.set_value_clamped(val))
            row.addWidget(b); self.presets.append((float(p), b))
        self.b_max = QPushButton("Макс"); self.b_max.setObjectName("ghost")
        self.b_max.setToolTip("Уся довжина плашки")
        self.b_max.clicked.connect(lambda: self.set_value_clamped(self.max_len or self.spin.value()))
        row.addWidget(self.b_max)
        v.addLayout(row)
        self.slider = QSlider(Qt.Orientation.Horizontal); self.slider.setSingleStep(1); self.slider.setPageStep(10)
        self.slider.setToolTip("Тривалість появи: від 1 с до довжини плашки (крок 0,1 с)")
        v.addWidget(self.slider)
        self.slider.valueChanged.connect(lambda i: self.spin.setValue(i / 10.0) if not self._sync else None)
        self.spin.valueChanged.connect(self._to_slider)
        self.spin.clamped.connect(lambda m: self._hint(f"Тривалість обмежено довжиною плашки: {m:g} с"))
        self._sync = False
        self.set_max(None)

    def _hint(self, msg: str):
        self.setToolTip(msg)
        if self.hint_cb:
            self.hint_cb(msg)

    def _to_slider(self, val: float):
        self._sync = True
        self.slider.setValue(int(round(val * 10)))
        self._sync = False

    def value(self) -> float:
        return self.spin.value()

    def setValue(self, v: float):
        self.spin.setValue(v)

    def set_value_clamped(self, v: float):
        if self.max_len is not None and v > self.max_len + 1e-6:
            v = self.max_len
            self._hint(f"Тривалість обмежено довжиною плашки: {v:g} с")
        self.spin.setValue(v)

    def set_max(self, max_len: float | None):
        """Найбільша тривалість = довжина кліпу (core.timing.clip_play_length) або None."""
        self.max_len = max_len
        has = max_len is not None
        self.spin.setMaximum(max_len if has else 36000.0)
        for val, b in self.presets:
            over = has and val > max_len + 1e-6     # type: ignore[operator]
            b.setEnabled(not over)
            b.setToolTip(f"Довше за плашку (макс. {max_len:g} с)" if over else f"{val:g} с")
        self.b_max.setVisible(has)
        self.slider.setVisible(has)
        if has:
            self.b_max.setToolTip(f"Уся довжина плашки: {max_len:g} с")
            self.slider.blockSignals(True)
            self.slider.setRange(int(round(min(self.SLIDER_MIN, max_len) * 10)), int(round(max_len * 10)))  # type: ignore[operator]
            self.slider.blockSignals(False)
            self._to_slider(self.spin.value())


_EXP_MAIN_QSS = "QPushButton#primary { border-top-right-radius:0; border-bottom-right-radius:0; padding:0 14px; }"


class ExportButton(QWidget):
    """Кнопка «Експорт» з двох частин: головна — експорт в один клік (під час експорту показує прогрес
    і скасовує повторним кліком), вузька «▾» — діалог експорту з усіма параметрами."""
    clicked = Signal()
    menuRequested = Signal()

    def __init__(self, text: str = "Експорт", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QHBoxLayout, QPushButton
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.main = QPushButton(text); self.main.setObjectName("primary")
        self.more = QPushButton("▾"); self.more.setObjectName("primary"); self.more.setFixedWidth(30)
        for b in (self.main, self.more):          # одна висота — «▾» прилягає до кнопки без щілини
            b.setFixedHeight(32)
        self.main.setStyleSheet(_EXP_MAIN_QSS)
        self.more.setStyleSheet("QPushButton#primary { border-top-left-radius:0; border-bottom-left-radius:0; "
                                "border-left:1px solid rgba(0,0,0,0.22); padding:0; }")
        self.main.setToolTip("Експортувати всі відео в останню папку з останніми налаштуваннями (Ctrl+E)")
        self.more.setToolTip("Параметри експорту…"); self.more.setAccessibleName("Параметри експорту")
        self.main.clicked.connect(self.clicked); self.more.clicked.connect(self.menuRequested)
        lay.addWidget(self.main); lay.addWidget(self.more)
        self._idle_text = text
        self._busy = False

    def setText(self, t: str):  # як у QPushButton
        self._idle_text = t
        if not self._busy:
            self.main.setText(t)

    def text(self) -> str:
        return self.main.text()

    def setIcon(self, ico):
        self.main.setIcon(ico)

    def is_busy(self) -> bool:
        return self._busy

    def set_progress(self, text, frac: float):
        """text=None — звичайний стан. Інакше — текст і заповнення кнопки на frac (0..1)."""
        self._busy = text is not None
        self.more.setEnabled(not self._busy)
        if not self._busy:
            self.main.setText(self._idle_text)
            self.main.setStyleSheet(_EXP_MAIN_QSS)
            self.main.setToolTip("Експортувати всі відео в останню папку з останніми налаштуваннями (Ctrl+E)")
            return
        f = max(0.001, min(0.999, frac))
        self.main.setText(text)
        self.main.setToolTip("Натисніть, щоб зупинити експорт")
        self.main.setStyleSheet(
            "QPushButton#primary { border-top-right-radius:0; border-bottom-right-radius:0; padding:0 14px; "
            f"background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #ff3d6e,stop:{f:.3f} #ff3d6e,"
            f"stop:{f + 0.0005:.4f} #5a2333,stop:1 #5a2333); }}")
