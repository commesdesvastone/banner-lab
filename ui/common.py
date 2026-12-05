"""Спільне для модулів головного вікна: константи, дрібні хелпери, віджети."""
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPen, QPainter
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QListWidget, QPushButton, QDoubleSpinBox)


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv"}
VIDEO_FILTER = "Відео (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv);;Усі файли (*)"
GHOST = "ghost"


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


class ProfileListWidget(QListWidget):
    """Список профілів із прямим Drag & Drop банерів і контекстним меню ПКМ."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setAcceptDrops(True)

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



class VideoDropOverlay(QWidget):
    """Сучасна пульсуюча анімація зони скидання відео поверх 9:16 екрана."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._phase = 0.0
        self._count = 1
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def start(self, count: int = 1):
        self._count = max(1, count)
        if not self.isVisible():
            self._phase = 0.0
            self.show()
            self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self):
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
        from PySide6.QtCore import QRectF, QPointF
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if w < 40 or h < 40:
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
