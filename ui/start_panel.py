"""Порожній стан у прев'ю, поки відео не завантажено («Тихий режим»): одна велика зона «Перетягни відео сюди»,
під текстом — «Відкрити проєкт…» і останні проєкти. Плашку для нових відео вибирають у лівій колонці."""
from __future__ import annotations
import os
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy

MAX_RECENT = 8


def add_recent(ui_state: dict, path: str):
    """Додає проєкт на початок списку останніх (без дублів, до 8 штук)."""
    rec = [p for p in ui_state.get("recent_projects", []) if os.path.normcase(p) != os.path.normcase(path)]
    ui_state["recent_projects"] = [path] + rec[: MAX_RECENT - 1]


class _DropZone(QWidget):
    """Велика пунктирна зона: перетягування або клік — вибір відео."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, _):
        g = QPainter(self); g.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        pen = QPen(QColor("#ff3d6e" if self._hover else "#34303f"), 1.5, Qt.PenStyle.DashLine); pen.setDashPattern([5, 4])
        g.setPen(pen); g.setBrush(QColor(255, 61, 110, 10) if self._hover else QColor("#0f0e13"))
        g.drawRoundedRect(r, 8, 8)
        c = QPointF(r.center().x(), r.center().y() - 26)
        g.setPen(QPen(QColor("#ff3d6e"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        g.drawLine(QPointF(c.x(), c.y() + 10), QPointF(c.x(), c.y() - 10))
        g.drawPolyline([QPointF(c.x() - 8, c.y() - 2), QPointF(c.x(), c.y() - 10), QPointF(c.x() + 8, c.y() - 2)])
        g.drawLine(QPointF(c.x() - 11, c.y() + 15), QPointF(c.x() + 11, c.y() + 15))
        g.setPen(QColor("#ffffff"))
        f = g.font(); f.setPointSizeF(13); f.setBold(True); g.setFont(f)
        g.drawText(QRectF(r.left(), c.y() + 28, r.width(), 26), Qt.AlignmentFlag.AlignCenter, "Перетягни відео сюди")
        f.setPointSizeF(9.5); f.setBold(False); g.setFont(f); g.setPen(QColor("#6f6a7c"))
        g.drawText(QRectF(r.left(), c.y() + 54, r.width(), 22), Qt.AlignmentFlag.AlignCenter,
                   "одне або цілу пачку · або клацни, щоб вибрати")
        g.end()


class StartPanel(QWidget):
    """win — головне вікно (open_video_batch, open_project, _ui_state). Суцільне тло: під ним не видно прев'ю."""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("StartPanel { background:#0c0b10; }")
        lay = QVBoxLayout(self); lay.setContentsMargins(8, 8, 8, 8); lay.setSpacing(0)
        self.zone = _DropZone(); self.zone.clicked.connect(win.open_video_batch)
        self.zone.setToolTip("MP4 · MOV · MKV · WEBM")
        self.zone.setMaximumHeight(460)
        lay.addStretch(1); lay.addWidget(self.zone, 4); lay.addStretch(1)

        # під текстом зони — дрібні сірі посилання: «Відкрити проєкт…» та останні проєкти
        self.foot = QWidget(self.zone); self.foot.setObjectName("start_foot")
        self.foot.setStyleSheet("QWidget#start_foot { background:transparent; } "
                                "QPushButton#startlink { background:transparent; border:0; color:#6f6a7c; padding:2px 4px; "
                                "font-size:12px; font-weight:400; } QPushButton#startlink:hover { color:#ffffff; } "
                                "QLabel { color:#4d4858; font-size:12px; background:transparent; }")
        foot = QHBoxLayout(self.foot); foot.setContentsMargins(0, 0, 0, 0); foot.setSpacing(2)
        b_proj = QPushButton("Відкрити проєкт…"); b_proj.setObjectName("startlink")
        b_proj.setCursor(Qt.CursorShape.PointingHandCursor); b_proj.clicked.connect(lambda: win.open_project())
        foot.addWidget(b_proj)
        self.lbl_recent_h = QLabel("·  останні:")
        foot.addWidget(self.lbl_recent_h)
        self.recent_box = QHBoxLayout(); self.recent_box.setSpacing(0)
        foot.addLayout(self.recent_box)
        self.zone.installEventFilter(self)
        self.refresh_recent()

    def eventFilter(self, obj, ev):
        if obj is self.zone and ev.type() == ev.Type.Resize:
            self._place_foot()
        return False

    def _place_foot(self):
        """Посилання — по центру зони, під підказкою (вона на c.y + 54 … 76, де c.y = центр − 26)."""
        self.foot.adjustSize()
        w, h = int(self.foot.width()), int(self.foot.height())
        zw, zh = int(self.zone.width()), int(self.zone.height())
        self.foot.move(max(0, (zw - w) // 2), zh // 2 - 26 + 86)
        self.foot.resize(min(w, zw), h)

    def refresh_recent(self):
        while self.recent_box.count():
            it = self.recent_box.takeAt(0)
            if it.widget(): it.widget().deleteLater()
        rec = [p for p in self.win._ui_state.get("recent_projects", []) if os.path.exists(p)][:3]
        self.lbl_recent_h.setVisible(bool(rec))
        for p in rec:
            b = QPushButton(Path(p).stem); b.setObjectName("startlink"); b.setToolTip(p)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, path=p: self.win.open_project(path))
            self.recent_box.addWidget(b)
        self._place_foot()

    def showEvent(self, e):
        self.refresh_recent(); super().showEvent(e)

    # перетягування відео прямо на порожній стан
    def dragEnterEvent(self, e):
        self.win.dragEnterEvent(e)

    def dragMoveEvent(self, e):
        self.win.dragEnterEvent(e)

    def dragLeaveEvent(self, e):
        if getattr(self.win, "drop_overlay", None):
            self.win.drop_overlay.stop()

    def dropEvent(self, e):
        self.win.handle_video_drop(e)
