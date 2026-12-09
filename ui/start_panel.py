"""Порожній стан у прев'ю, поки відео не завантажено («Тихий режим»): одна велика зона «Перетягни відео сюди»,
під нею — рядок карток плашок (вибрана стане на кожне нове відео сама)."""
from __future__ import annotations
import os
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, QSize, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton,
                               QScrollArea, QFrame)

MAX_RECENT = 8
CARD_ICON = (120, 68)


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
    """win — головне вікно (open_video_batch, open_project, new_profile, library, _profile_icon, _ui_state)."""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("StartPanel { background:transparent; }")
        lay = QVBoxLayout(self); lay.setContentsMargins(8, 8, 8, 8); lay.setSpacing(14)
        self.zone = _DropZone(); self.zone.clicked.connect(win.open_video_batch)
        self.zone.setToolTip("MP4 · MOV · MKV · WEBM")
        lay.addWidget(self.zone, 1)

        self.lbl_cards = QLabel("Плашка для нових відео"); self.lbl_cards.setObjectName("dim")
        lay.addWidget(self.lbl_cards)
        self.cards_w = QWidget(); self.cards = QHBoxLayout(self.cards_w)
        self.cards.setContentsMargins(0, 0, 0, 0); self.cards.setSpacing(10)
        sc = QScrollArea(); sc.setWidget(self.cards_w); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setFixedHeight(CARD_ICON[1] + 50)
        lay.addWidget(sc)

        foot = QHBoxLayout(); foot.setSpacing(4)
        self.recent_box = QHBoxLayout(); self.recent_box.setSpacing(2)
        self.lbl_recent_h = QLabel("Останні:"); self.lbl_recent_h.setObjectName("dim")
        b_proj = QPushButton("Відкрити проєкт…"); b_proj.setObjectName("link"); b_proj.clicked.connect(lambda: win.open_project())
        foot.addWidget(self.lbl_recent_h); foot.addLayout(self.recent_box); foot.addStretch(1); foot.addWidget(b_proj)
        lay.addLayout(foot)
        self.refresh_recent()

    # --- картки плашок ---
    def selected_profile_id(self):
        st = self.win._ui_state
        pid = st.get("last_applied_profile_id") or self.win.current_profile_id
        return pid if pid in self.win.library.profiles else None

    def refresh_cards(self):
        while self.cards.count():
            it = self.cards.takeAt(0)
            if it.widget(): it.widget().deleteLater()
        sel = self.selected_profile_id()
        for p in self.win.library.profiles.values():
            b = QToolButton(); b.setObjectName("card_btn"); b.setCheckable(True); b.setChecked(p.id == sel)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIcon(self.win._profile_icon(p)); b.setIconSize(QSize(*CARD_ICON))
            name = p.name if len(p.name) <= 16 else p.name[:15] + "…"
            b.setText(name); b.setToolTip(f"{p.name}: стане на кожне нове відео з налаштуваннями «Додати на відео»")
            b.setFixedWidth(CARD_ICON[0] + 16)
            b.clicked.connect(lambda _=False, pid=p.id: self._pick(pid))
            self.cards.addWidget(b)
        add = QToolButton(); add.setObjectName("card_add"); add.setText("+"); add.setToolTip("Нова плашка (відео з зеленим фоном)")
        add.setAccessibleName("Нова плашка")
        add.setFixedSize(CARD_ICON[0] + 16, CARD_ICON[1] + 32); add.clicked.connect(self.win.new_profile)
        self.cards.addWidget(add)
        self.cards.addStretch(1)
        self.lbl_cards.setText("Плашка для нових відео" if self.win.library.profiles else
                               "Спершу додай плашку — відео з зеленим фоном")

    def _pick(self, pid: str):
        """Вибрана картка — плашка, яка сама стане на кожне нове відео (як подвійний клік по ній з відео)."""
        self.win._ui_state["last_applied_profile_id"] = pid
        self.win.current_profile_id = pid
        self.win._save_state(); self.win.refresh_profiles()
        prof = self.win.profile_of(pid)
        if prof:
            self.win.statusBar().showMessage(f"«{prof.name}» стане на кожне нове відео", 4000)

    def refresh_recent(self):
        while self.recent_box.count():
            it = self.recent_box.takeAt(0)
            if it.widget(): it.widget().deleteLater()
        rec = [p for p in self.win._ui_state.get("recent_projects", []) if os.path.exists(p)][:3]
        self.lbl_recent_h.setVisible(bool(rec))
        for p in rec:
            b = QPushButton(Path(p).stem); b.setObjectName("link"); b.setToolTip(p)
            b.clicked.connect(lambda _=False, path=p: self.win.open_project(path))
            self.recent_box.addWidget(b)

    def showEvent(self, e):
        self.refresh_recent(); self.refresh_cards(); super().showEvent(e)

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
