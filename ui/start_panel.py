"""Стартовий екран у прев'ю, поки відео не завантажено: перетягування, кнопки, останні проєкти, 3 кроки."""
from __future__ import annotations
import os
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy

MAX_RECENT = 8


def add_recent(ui_state: dict, path: str):
    """Додає проєкт на початок списку останніх (без дублів, до 8 штук)."""
    rec = [p for p in ui_state.get("recent_projects", []) if os.path.normcase(p) != os.path.normcase(path)]
    ui_state["recent_projects"] = [path] + rec[: MAX_RECENT - 1]


class _DropIcon(QWidget):
    def __init__(self):
        super().__init__(); self.setFixedSize(56, 56)

    def paintEvent(self, _):
        g = QPainter(self); g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setPen(Qt.PenStyle.NoPen); g.setBrush(QColor("#ff2e63")); g.drawEllipse(QRectF(0, 0, 56, 56))
        pen = QPen(QColor("#ffffff"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        g.setPen(pen); c = 28.0
        g.drawLine(QPointF(c, c + 9), QPointF(c, c - 9))
        g.drawPolyline([QPointF(c - 7, c - 2), QPointF(c, c - 9), QPointF(c + 7, c - 2)])
        g.drawLine(QPointF(c - 9, c + 13), QPointF(c + 9, c + 13))
        g.end()


class StartPanel(QWidget):
    """win — головне вікно (open_video, open_video_batch, open_project, handle_video_drop, _ui_state)."""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("StartPanel { background:#0c0b10; border-radius:10px; }")
        lay = QVBoxLayout(self); lay.setContentsMargins(18, 22, 18, 18); lay.setSpacing(10)
        ico_row = QHBoxLayout(); ico_row.addStretch(); ico_row.addWidget(_DropIcon()); ico_row.addStretch()
        lay.addStretch(1)
        lay.addLayout(ico_row)
        t = QLabel("Перетягніть відео сюди"); t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t.setStyleSheet("font-size:15px; font-weight:700; color:#ffffff;")
        s = QLabel("MP4 · MOV · MKV · WEBM — одне або цілу пачку"); s.setAlignment(Qt.AlignmentFlag.AlignCenter); s.setObjectName("dim")
        s.setWordWrap(True)
        lay.addWidget(t); lay.addWidget(s)
        b1 = QPushButton("Вибрати відео"); b1.setObjectName("primary"); b1.clicked.connect(win.open_video)
        b2 = QPushButton("Пачка"); b2.clicked.connect(win.open_video_batch)
        b3 = QPushButton("Відкрити проєкт"); b3.clicked.connect(lambda: win.open_project())
        row = QHBoxLayout(); row.setSpacing(6); row.addWidget(b1); row.addWidget(b2)
        lay.addLayout(row); lay.addWidget(b3)

        self.lbl_recent_h = QLabel("ОСТАННІ ПРОЄКТИ"); self.lbl_recent_h.setObjectName("h")
        lay.addSpacing(6); lay.addWidget(self.lbl_recent_h)
        self.recent_box = QVBoxLayout(); self.recent_box.setSpacing(4); lay.addLayout(self.recent_box)

        steps = QLabel("<b style='color:#fff'>1.</b> Додайте плашку з зеленим фоном у бібліотеку<br>"
                       "<b style='color:#fff'>2.</b> Киньте відео — «Додати на відео» розставить плашки<br>&nbsp;&nbsp;&nbsp;&nbsp;або затисніть ПКМ на картці й перетягніть її на кадр<br>"
                       "<b style='color:#fff'>3.</b> Підправте на таймлайні й натисніть «Експорт»")
        steps.setWordWrap(True); steps.setObjectName("dim")
        steps.setStyleSheet("border:1px solid #262230; border-radius:10px; padding:10px; line-height:150%;")
        lay.addSpacing(6); lay.addWidget(steps)
        lay.addStretch(2)
        self.refresh_recent()

    def refresh_recent(self):
        while self.recent_box.count():
            it = self.recent_box.takeAt(0)
            if it.widget(): it.widget().deleteLater()
        rec = [p for p in self.win._ui_state.get("recent_projects", []) if os.path.exists(p)][:5]
        self.lbl_recent_h.setVisible(bool(rec))
        for p in rec:
            b = QPushButton(Path(p).stem); b.setObjectName("ghost"); b.setToolTip(p)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setStyleSheet("text-align:left; padding:6px 10px;")
            b.clicked.connect(lambda _=False, path=p: self.win.open_project(path))
            self.recent_box.addWidget(b)

    def showEvent(self, e):
        self.refresh_recent(); super().showEvent(e)

    # перетягування відео прямо на стартовий екран
    def dragEnterEvent(self, e):
        self.win.dragEnterEvent(e)

    def dragMoveEvent(self, e):
        self.win.dragEnterEvent(e)

    def dragLeaveEvent(self, e):
        if getattr(self.win, "drop_overlay", None):
            self.win.drop_overlay.stop()

    def dropEvent(self, e):
        self.win.handle_video_drop(e)
