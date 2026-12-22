"""Побудова інтерфейсу: шапка, панелі, прев'ю, інспектор.
(Частина MainWindow; методи працюють з тим самим self.)"""
from PySide6.QtCore import Qt, QSize, QObject, QEvent, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QPen, QIcon, QPixmap, QPainter, QBrush
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget, QGraphicsOpacityEffect,
                               QListWidget, QListWidgetItem, QPushButton, QLabel, QComboBox, QSpinBox, QCheckBox, QSlider, QScrollArea, QFormLayout, QToolButton, QFrame,
                               QLineEdit, QTabWidget, QMenu, QSizePolicy)

from core.models import PAUSE, OVERLAY
from .timeline import TimelineWidget
from core.updater import APP_VERSION
from .icons import ico_export, ico_update, ico_trash, ico_trim, ico_undo, ico_fullscreen, ico_chevron
CTRL_DIM = 0.6                              # рядок керування, поки миша не над прев'ю
LEFT_W, RAIL_W, RAIL_ICON = 220, 56, 40   # ліва колонка: повна / згорнута смужка, мініатюра плашки
from .common import autohide_scrollbar, spin, ProfileListWidget, QueueListWidget, VideoDropOverlay, ExportButton, QUEUE_ICON, GHOST

LIB_ICON = (128, 72)       # мініатюра картки плашки в лівій колонці (≈16:9)
INSPECTOR_W = 264          # ширина інспектора, коли вибрано появу


class _HoverDim(QObject):
    """Миша над прев'ю — рядок керування яскравий, інакше тьмяний."""

    def __init__(self, win):
        super().__init__(win); self.win = win

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.Enter:
            self.win.set_controls_dim(False)
        elif t == QEvent.Type.Leave:
            self.win.set_controls_dim(True)
        return False



class BuildMixin:
    @staticmethod
    def _play_icon(playing: bool) -> QIcon:
        from PySide6.QtCore import QPointF
        pm = QPixmap(48, 48); pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QBrush(QColor("#0c0b10"))); p.setPen(Qt.PenStyle.NoPen)
        if playing:
            p.drawRoundedRect(15, 13, 6, 22, 2, 2)
            p.drawRoundedRect(27, 13, 6, 22, 2, 2)
        else:
            p.drawPolygon([QPointF(18, 13), QPointF(18, 35), QPointF(36, 24)])
        p.end(); return QIcon(pm)

    @staticmethod
    def _speaker_pixmap() -> QPixmap:
        from PySide6.QtCore import QPointF
        pm = QPixmap(20, 20); pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QBrush(QColor("#8b8798"))); p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon([QPointF(3, 8), QPointF(7, 8), QPointF(11, 4), QPointF(11, 16), QPointF(7, 12), QPointF(3, 12)])
        p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor("#8b8798"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(11, 6, 5, 8, -45 * 16, 90 * 16)
        p.end(); return pm

    def build_ui(self):
        """«Тихий режим»: шапка (☰ · назва відео · Експорт), ліва колонка «Плашки | Відео», кадр майже на все
        вікно з одним тьмяним рядком керування, інспектор — лише коли вибрано появу, тонкий таймлайн."""
        root = QWidget(); root.setObjectName("root")
        root_lay = QVBoxLayout(root)
        root_lay.setContentsMargins(16, 0, 16, 12)
        root_lay.setSpacing(12)
        self._root_lay = root_lay
        # схованка: віджети, які лишились для сумісності (і з'являються на весь екран), але не займають місця
        self._hidden = QWidget(root); self._hidden.hide()

        # --- 1. Шапка 48 px: ☰ · назва відео · N відео · Експорт ---
        self._header = QWidget(); self._header.setFixedHeight(48)
        nav_top = QHBoxLayout(self._header); nav_top.setContentsMargins(0, 0, 0, 0); nav_top.setSpacing(10)
        self._nav_top = nav_top

        self.btn_undo = QPushButton(self._hidden); self.btn_undo.setIcon(ico_undo(False)); self.btn_undo.setToolTip("Скасувати (Ctrl+Z)")
        self.btn_redo = QPushButton(self._hidden); self.btn_redo.setIcon(ico_undo(True)); self.btn_redo.setToolTip("Повторити (Ctrl+Y)")
        self.btn_undo.clicked.connect(self.undo); self.btn_redo.clicked.connect(self.redo)
        self.btn_undo.setEnabled(False); self.btn_redo.setEnabled(False)

        self.btn_proj = QPushButton("☰"); self.btn_proj.setObjectName("ghost")
        self.btn_proj.setToolTip("Меню"); self.btn_proj.setAccessibleName("Меню"); self.btn_proj.setFixedSize(36, 32)
        self.btn_proj.setStyleSheet("QPushButton::menu-indicator { image:none; width:0; } QPushButton { font-size:17px; padding:0; }")
        proj_menu = QMenu(self)
        proj_menu.addAction("Відкрити відео…  (Ctrl+O)", self.open_video)
        proj_menu.addAction("Додати відео в чергу…", self.add_videos_to_queue)
        proj_menu.addAction("Нова плашка…", self.new_profile)
        proj_menu.addSeparator()
        self.act_undo = proj_menu.addAction(ico_undo(False), "Скасувати  (Ctrl+Z)", self.undo)
        self.act_redo = proj_menu.addAction(ico_undo(True), "Повторити  (Ctrl+Y)", self.redo)
        pls_menu = proj_menu.addMenu("Плашки на таймлайні")
        self.act_sel_all = pls_menu.addAction("Вибрати всі  (Ctrl+A)", self.select_all_placements)
        pls_menu.addSeparator()
        self.act_clear_cur = pls_menu.addAction(ico_trash(), "Видалити на цьому відео", self.clear_all_placements)
        self.act_clear_all = pls_menu.addAction(ico_trash(), "Видалити на всіх відео", self.clear_placements_all_videos)
        self.act_clear_all.setVisible(False)
        proj_menu.addSeparator()
        proj_menu.addAction("Відкрити проєкт…", self.open_project)
        proj_menu.addAction("Зберегти проєкт  (Ctrl+S)", self.save_project)
        proj_menu.addAction("Зберегти як…", lambda: self.save_project(True))
        proj_menu.addSeparator()
        proj_menu.addAction(ico_export("#b9b4c6"), "Експорт з параметрами…", self.export_video)
        # оновлення, звіт про помилку й папка журналів — у вікні «Налаштування»
        self.act_settings = proj_menu.addAction("Налаштування…  (Ctrl+,)", self.open_settings)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_settings)
        self.btn_proj.setMenu(proj_menu)
        proj_menu.aboutToShow.connect(lambda: (self.act_undo.setEnabled(bool(self._undo_stack)),
                                               self.act_redo.setEnabled(bool(self._redo_stack))))

        self.lbl_head = QLabel(""); self.lbl_head.setObjectName("head")
        self.lbl_head.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_head.setTextFormat(Qt.TextFormat.RichText)
        # назва проєкту / «збережено» — у заголовку вікна; мітки лишаються для сумісності
        self.lbl_projname = QLabel("Новий проєкт", self._hidden); self.lbl_projname.setObjectName("projname")
        self.lbl_saved = QLabel("", self._hidden); self.lbl_saved.setObjectName("saved")

        self.btn_update = QPushButton("Оновити"); self.btn_update.setIcon(ico_update("#544f63")); self.btn_update.setObjectName("ghost")
        self.btn_update.setEnabled(False)
        self.btn_update.setToolTip(f"Перевірка оновлень (v{APP_VERSION})… Налаштування: ☰ → Налаштування…")
        self.btn_update.clicked.connect(self.open_updater)
        self.btn_update.setVisible(False)       # показується лише коли є оновлення

        b_exp = ExportButton("Експорт"); b_exp.setIcon(ico_export("#ffffff"))
        b_exp.clicked.connect(self.export_quick); b_exp.menuRequested.connect(self.export_video)
        self.btn_export = b_exp
        nav_top.addWidget(self.btn_proj); nav_top.addWidget(self.lbl_head, 1)
        nav_top.addWidget(self.btn_update); nav_top.addWidget(b_exp)
        root_lay.addWidget(self._header)

        # стара смуга черги (◀ ▶) — замінена списком «Відео»; кнопки лишаються для сумісності
        self.queue_bar = QFrame(self._hidden)
        self.btn_q_prev = QPushButton("◀", self.queue_bar); self.btn_q_prev.clicked.connect(lambda: self.step_queue(-1))
        self.btn_q_next = QPushButton("▶", self.queue_bar); self.btn_q_next.clicked.connect(lambda: self.step_queue(1))
        self.lbl_queue = QLabel("", self.queue_bar)

        # --- 2. Основна зона ---
        body = QHBoxLayout(); body.setSpacing(16)

        # Ліва колонка ~220 px: перемикач «Плашки | Відео · N», без рамок і заголовків
        self.left_card = QFrame(); self.left_card.setObjectName("side"); self.left_card.setFixedWidth(LEFT_W)
        lcl = QVBoxLayout(self.left_card); lcl.setContentsMargins(0, 0, 0, 0); lcl.setSpacing(0)
        self.left_panel = QWidget()
        lv = QVBoxLayout(self.left_panel); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(10)
        seg = QWidget(); seg.setObjectName("seg2"); sh = QHBoxLayout(seg); sh.setContentsMargins(3, 3, 3, 3); sh.setSpacing(2)
        self.btn_seg_banners = QPushButton("Плашки"); self.btn_seg_videos = QPushButton("Відео")
        for i, b in enumerate((self.btn_seg_banners, self.btn_seg_videos)):
            b.setObjectName("seg2btn"); b.setCheckable(True); b.setAutoExclusive(True)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, i=i: self.show_left_page(i))
            sh.addWidget(b)
        self.btn_seg_banners.setChecked(True)
        seg_row = QHBoxLayout(); seg_row.setContentsMargins(0, 0, 0, 0); seg_row.setSpacing(4)
        seg_row.addWidget(seg, 1)
        self.btn_left_collapse = QToolButton(); self.btn_left_collapse.setObjectName("rail_btn"); self.btn_left_collapse.setIcon(ico_chevron(True))
        self.btn_left_collapse.setIconSize(QSize(16, 16)); self.btn_left_collapse.setToolTip("Згорнути панель (Ctrl+B)"); self.btn_left_collapse.setAccessibleName("Згорнути колонку")
        self.btn_left_collapse.setFixedSize(24, 30); self.btn_left_collapse.clicked.connect(lambda: self.set_left_collapsed(True))
        # кошик черги — поруч із «Відео · N»; видно лише на вкладці «Відео», коли відео кілька
        self.btn_q_clear = QToolButton(); self.btn_q_clear.setObjectName("rail_btn"); self.btn_q_clear.setIcon(ico_trash("#ff6b8b"))
        self.btn_q_clear.setIconSize(QSize(16, 16)); self.btn_q_clear.setFixedSize(28, 30)
        self.btn_q_clear.setAccessibleName("Прибрати всі відео з черги")
        self.btn_q_clear.clicked.connect(self.remove_all_from_queue); self.btn_q_clear.hide()
        seg_row.addWidget(self.btn_q_clear)
        seg_row.addWidget(self.btn_left_collapse)
        lv.addLayout(seg_row)
        self.left_stack = QStackedWidget()

        self.profile_list = ProfileListWidget(self)
        self.profile_list.setObjectName("library")
        self.profile_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.profile_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.profile_list.setMovement(QListWidget.Movement.Static)
        self.profile_list.setFlow(QListWidget.Flow.LeftToRight); self.profile_list.setWrapping(True)
        self.profile_list.setIconSize(QSize(*LIB_ICON)); self.profile_list.setGridSize(QSize(LIB_ICON[0] + 18, LIB_ICON[1] + 58))
        self.profile_list.setUniformItemSizes(True)
        self.profile_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        autohide_scrollbar(self.profile_list)
        self.profile_list.setWordWrap(True); self.profile_list.setSpacing(0)
        self.profile_list.currentItemChanged.connect(self.on_profile_selected)
        self.profile_list.itemDoubleClicked.connect(           # як перетягування: «На всю довжину відео» без діалогу
            lambda it: None if self._is_add_tile(it) else self.add_placement_at(it.data(Qt.ItemDataRole.UserRole)))
        self.profile_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.profile_list.customContextMenuRequested.connect(self.on_profile_context_menu)
        self.profile_list.setToolTip("Двічі клацніть або перетягніть на кадр — плашка на всю довжину відео замість "
                                     "наявних, у пачці — на всіх відео (і далі сама на нові відео) · ПКМ — дії")
        ppage = QWidget(); pv = QVBoxLayout(ppage); pv.setContentsMargins(0, 0, 0, 0); pv.setSpacing(8)
        self.btn_new_prof = QPushButton("+  Нова плашка"); self.btn_new_prof.setObjectName("dashed")
        self.btn_new_prof.setToolTip("Додати плашку (відео з зеленим фоном) — або перетягніть файл у список")
        self.btn_new_prof.setAccessibleName("Нова плашка"); self.btn_new_prof.clicked.connect(self.new_profile)
        pv.addWidget(self.profile_list, 1); pv.addWidget(self.btn_new_prof)
        self.left_stack.addWidget(ppage)

        qpage = QWidget(); qv = QVBoxLayout(qpage); qv.setContentsMargins(0, 0, 0, 0); qv.setSpacing(8)
        self.queue_list = QueueListWidget(); self.queue_list.setObjectName("queue")
        self.queue_list.setIconSize(QSize(QUEUE_ICON[0], QUEUE_ICON[1]))
        self.queue_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        autohide_scrollbar(self.queue_list)
        self.queue_list.setTextElideMode(Qt.TextElideMode.ElideMiddle); self.queue_list.setWordWrap(False)
        self.queue_list.itemClicked.connect(lambda it: self.step_queue(self.queue_list.row(it) - self._queue_idx))
        self.queue_list.remove_requested.connect(self.remove_from_queue)          # × на рядку (при наведенні)
        self.queue_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self.queue_context_menu)
        self.btn_q_add = QPushButton("+  Додати відео"); self.btn_q_add.setObjectName("dashed")
        self.btn_q_add.setToolTip("Додати відео в чергу (або перетягніть файли у вікно)")
        self.btn_q_add.setAccessibleName("Додати відео в чергу")
        self.btn_q_add.clicked.connect(self.add_videos_to_queue)
        qv.addWidget(self.queue_list, 1); qv.addWidget(self.btn_q_add)
        self.left_stack.addWidget(qpage)
        lv.addWidget(self.left_stack, 1)
        self.lbl_queue_h = QLabel("", self._hidden)          # колишній заголовок «ЧЕРГА ВІДЕО» — тепер у перемикачі
        self.lbl_prof_h = QLabel("", self._hidden)
        lcl.addWidget(self.left_panel, 1)

        # Згорнута колонка (Ctrl+B): вузька смужка з мініатюрами плашок, «+» і лічильником відео
        self.left_rail = QWidget(); rv = QVBoxLayout(self.left_rail); rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(6)
        self.btn_left_expand = QToolButton(); self.btn_left_expand.setObjectName("rail_btn"); self.btn_left_expand.setIcon(ico_chevron(False))
        self.btn_left_expand.setIconSize(QSize(16, 16)); self.btn_left_expand.setToolTip("Розгорнути панель (Ctrl+B)"); self.btn_left_expand.setAccessibleName("Розгорнути колонку")
        self.btn_left_expand.setFixedSize(RAIL_W - 8, 30); self.btn_left_expand.clicked.connect(lambda: self.set_left_collapsed(False))
        rv.addWidget(self.btn_left_expand, 0, Qt.AlignmentFlag.AlignHCenter)
        self.rail_list = QListWidget(); self.rail_list.setObjectName("rail")
        self.rail_list.setIconSize(QSize(RAIL_ICON, RAIL_ICON)); self.rail_list.setSpacing(2)
        self.rail_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        autohide_scrollbar(self.rail_list)
        self.rail_list.currentItemChanged.connect(self._on_rail_selected)
        self.rail_list.itemDoubleClicked.connect(lambda it: self.add_placement_at(it.data(Qt.ItemDataRole.UserRole)))
        rv.addWidget(self.rail_list, 1)
        self.btn_rail_new = QToolButton(); self.btn_rail_new.setObjectName("rail_btn"); self.btn_rail_new.setText("+")
        self.btn_rail_new.setToolTip("Нова плашка"); self.btn_rail_new.setAccessibleName("Нова плашка")
        self.btn_rail_new.setFixedSize(RAIL_W - 8, 30); self.btn_rail_new.clicked.connect(self.new_profile)
        rv.addWidget(self.btn_rail_new, 0, Qt.AlignmentFlag.AlignHCenter)
        self.btn_rail_videos = QToolButton(); self.btn_rail_videos.setObjectName("rail_badge")
        self.btn_rail_videos.setFixedSize(RAIL_W - 8, 26)
        self.btn_rail_videos.clicked.connect(lambda: (self.set_left_collapsed(False), self.show_left_page(1)))
        rv.addWidget(self.btn_rail_videos, 0, Qt.AlignmentFlag.AlignHCenter)
        self.left_rail.hide()
        lcl.addWidget(self.left_rail, 1)
        QShortcut(QKeySequence("Ctrl+B"), self, activated=lambda: self.set_left_collapsed(not self._left_collapsed))
        self._left_collapsed = bool(getattr(self, "_ui_state", {}).get("left_collapsed", False))   # застосовується в кінці __init__
        body.addWidget(self.left_card)

        # Центр: кадр майже на все місце + один рядок керування (тьмяний, поки миша не над прев'ю)
        self.center_w = QWidget(); center_col = QVBoxLayout(self.center_w)
        center_col.setContentsMargins(0, 0, 0, 0); center_col.setSpacing(0)
        phone_wrap = QHBoxLayout(); phone_wrap.addStretch(1)
        self.phone_frame = QFrame(); self.phone_frame.setObjectName("stage")
        self.phone_frame.setMinimumWidth(300); self.phone_frame.setMaximumWidth(680)
        pf_lay = QVBoxLayout(self.phone_frame); pf_lay.setContentsMargins(0, 0, 0, 0); pf_lay.setSpacing(6)

        self.lbl_video_title = QLabel("", self._hidden)          # назва відео — у шапці
        self.lbl_info = QLabel("", self._hidden)
        self.btn_tl_toggle = QPushButton("Таймлайн", self._hidden); self.btn_tl_toggle.setCheckable(True)
        self.btn_tl_toggle.toggled.connect(self.toggle_timeline)
        # Інструменти прев'ю живуть у меню «•••»; на весь екран — кнопками в рядку керування
        self.btn_safe_zone = QPushButton("Safe"); self.btn_safe_zone.setCheckable(True)
        self.btn_safe_zone.setToolTip("Сітка безпечних зон TikTok / Reels (лише для прев'ю)")
        self.btn_safe_zone.toggled.connect(self.toggle_safe_zone)
        # «Fit» прибрано: кадр і так завжди вписується у вікно (PreviewView.resizeEvent, вихід з повного екрана)
        self.btn_clear_v = QPushButton("✕"); self.btn_clear_v.setAccessibleName("Закрити відео")
        self.btn_clear_v.setToolTip("Закрити відео: у пачці — прибрати його з черги. "
                                    "Файл на диску не видаляється. Ctrl+Z — повернути")
        self.btn_clear_v.clicked.connect(self.clear_video); self.btn_clear_v.setEnabled(False)
        # Повноекранне прев'ю — та сама сцена й ті самі шари плашок: перетягування, кути-ресайз, Safe-zone.
        self.btn_fullscreen = QPushButton(); self.btn_fullscreen.setCheckable(True)
        self.btn_fullscreen.setIcon(ico_fullscreen(False)); self.btn_fullscreen.setIconSize(QSize(16, 16))
        self.btn_fullscreen.setAccessibleName("На весь екран"); self.btn_fullscreen.setToolTip("На весь екран (F)")
        self.btn_fullscreen.toggled.connect(self.set_preview_fullscreen)
        QShortcut(QKeySequence(Qt.Key.Key_F), self, activated=self.btn_fullscreen.toggle)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._on_escape)
        for _b in (self.btn_safe_zone, self.btn_clear_v, self.btn_fullscreen):
            _b.setObjectName("tool"); _b.setFixedHeight(28)
            _b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            _b.setCursor(Qt.CursorShape.PointingHandCursor)
        for _b in (self.btn_clear_v, self.btn_fullscreen):
            _b.setFixedWidth(28); _b.setStyleSheet("padding:0;")

        view_wrap = QWidget(); vw_lay = QGridLayout(view_wrap); vw_lay.setContentsMargins(0, 0, 0, 0)
        from .start_panel import StartPanel
        self.empty_drop_lbl = StartPanel(self)      # порожній стан: лише зона перетягування
        self.drop_overlay = VideoDropOverlay(view_wrap)
        vw_lay.addWidget(self.view, 0, 0)
        vw_lay.addWidget(self.empty_drop_lbl, 0, 0)
        vw_lay.addWidget(self.drop_overlay, 0, 0)
        from .preview import KeyCheckOverlay
        self.key_check = KeyCheckOverlay(view_wrap, self.key_check_source)
        vw_lay.addWidget(self.key_check, 0, 0)
        self.pause_badge = QLabel("", view_wrap); self.pause_badge.setObjectName("badge")
        self.pause_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.pause_badge.move(10, 10); self.pause_badge.hide()
        pf_lay.addWidget(view_wrap, 1)

        self.seek_slider = QSlider(Qt.Orientation.Horizontal, self._hidden); self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_slider_scrubbing", True))
        self.seek_slider.sliderMoved.connect(lambda v: self.seek((v / 1000.0) * self.out_duration(), throttle=True) if self.info else None)
        self.seek_slider.sliderReleased.connect(self._on_slider_released)

        self.ctrl_row = QWidget(); self.ctrl_row.setObjectName("ctrl_row"); self.ctrl_row.setFixedHeight(40)
        tr = QHBoxLayout(self.ctrl_row); tr.setContentsMargins(0, 4, 0, 0); tr.setSpacing(8)
        self._ico_play = self._play_icon(False)
        self._ico_pause = self._play_icon(True)
        self.btn_play = QPushButton(""); self.btn_play.setObjectName("play")
        self.btn_play.setIcon(self._ico_play); self.btn_play.setIconSize(QSize(18, 18))
        self.btn_play.setFixedSize(32, 32); self.btn_play.setStyleSheet("border-radius:16px;")
        self.btn_play.setAccessibleName("Відтворити / пауза"); self.btn_play.setToolTip(
            "Відтворити / пауза (Пробіл) · ← → покадрово, з Shift — по секунді · Home / End")
        self.btn_play.clicked.connect(self.toggle_play)
        self.ed_time = QLineEdit("00:00.00"); self.ed_time.setObjectName("time"); self.ed_time.setFixedWidth(78)
        self.ed_time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ed_time.returnPressed.connect(self.goto_time)
        self.lbl_total = QLabel("/ 00:00.00"); self.lbl_total.setObjectName("time_total"); self.lbl_total.setMinimumWidth(74)
        QShortcut(QKeySequence("Ctrl+G"), self, activated=lambda: (self.ed_time.setFocus(), self.ed_time.selectAll()))
        self.vol = QSlider(Qt.Orientation.Horizontal, self._hidden); self.vol.setRange(0, 100); self.vol.setValue(80)
        self.vol.valueChanged.connect(lambda v: self.main_audio.setVolume(v / 100)); self.main_audio.setVolume(.8)
        self.btn_prev_pl = QPushButton("|◀", self._hidden); self.btn_next_pl = QPushButton("▶|", self._hidden)
        self.btn_prev_pl.clicked.connect(lambda: self.jump_placement(-1)); self.btn_next_pl.clicked.connect(lambda: self.jump_placement(1))
        # Safe / на весь екран / × (закрити відео) — завжди видно праворуч у рядку керування (без меню «•••»)
        tr.addStretch(1); tr.addWidget(self.btn_play); tr.addWidget(self.ed_time); tr.addWidget(self.lbl_total)
        tr.addStretch(1)
        tools = QHBoxLayout(); tools.setSpacing(4)
        for _b in (self.btn_safe_zone, self.btn_fullscreen, self.btn_clear_v):
            tools.addWidget(_b)
        tr.addLayout(tools)
        pf_lay.addWidget(self.ctrl_row)
        self._ctrl_fx = QGraphicsOpacityEffect(self.ctrl_row); self._ctrl_fx.setOpacity(CTRL_DIM)
        self.ctrl_row.setGraphicsEffect(self._ctrl_fx)
        self._hover_filter = _HoverDim(self)
        self.center_w.installEventFilter(self._hover_filter)
        self.center_w.setMouseTracking(True)

        phone_wrap.addWidget(self.phone_frame, 10)      # кадру — майже вся ширина центру
        phone_wrap.addStretch(1)
        center_col.addLayout(phone_wrap, 1)

        # Таймлайн ~96 px: тонкі доріжки, без заголовка й кнопок (дії — ПКМ і ☰)
        self.tl_wrap = QWidget()
        tl_wlay = QVBoxLayout(self.tl_wrap); tl_wlay.setContentsMargins(0, 0, 0, 0); tl_wlay.setSpacing(0)
        self.btn_pls = QPushButton("Плашки ▾", self._hidden); self.btn_pls.setMenu(pls_menu)

        self.timeline = TimelineWidget(self.editor_ctx)
        self.timeline.undoSnapshotRequested.connect(self.begin_gesture)
        self.timeline.navKey.connect(self.nav_key); self.view.navKey.connect(self.nav_key)
        self.timeline.set_compact(True)
        self.timeline.seekRequested.connect(lambda t: self.seek(t, throttle=True))
        self.timeline.scrubFinished.connect(lambda t: self.seek(t, throttle=False))
        self.timeline.selectionChanged.connect(self.select_from_timeline)
        self.timeline.multiSelectRequested.connect(self.select_many_from_timeline)
        self.timeline.hintRequested.connect(lambda t: self.statusBar().showMessage(t, 5000))
        self.timeline.edited.connect(self.on_timeline_edit); self.timeline.editFinished.connect(self.finish_gesture)
        self.timeline.deleteRequested.connect(self.delete_placement); self.timeline.duplicateRequested.connect(self.duplicate_placement)
        self.timeline.videoRemoveRequested.connect(self.clear_video)
        self.timeline.copyRequested.connect(self.copy_placement)
        self.timeline.pasteRequested.connect(self.paste_placement)
        self.timeline.clearAllRequested.connect(self.clear_all_placements)
        self.timeline.selectAllRequested.connect(self.select_all_placements)
        self.timeline.clearAllVideosRequested.connect(self.clear_placements_all_videos)
        self.tl_scroll = QScrollArea(); self.tl_scroll.setWidget(self.timeline); self.tl_scroll.setWidgetResizable(True)
        self.tl_scroll.setFrameShape(QFrame.Shape.NoFrame); self.tl_scroll.setFixedHeight(96)
        tl_wlay.addWidget(self.tl_scroll)
        self._tl_parent_layout = root_lay

        body.addWidget(self.center_w, 1)

        # Інспектор праворуч — прихований, поки не вибрано появу (клік на кадрі чи таймлайні)
        self.right_card = QFrame(); self.right_card.setObjectName("card")
        self.right_card.setMinimumWidth(0); self.right_card.setMaximumWidth(INSPECTOR_W)
        rc_lay = QVBoxLayout(self.right_card); rc_lay.setContentsMargins(14, 12, 12, 12); rc_lay.setSpacing(6)
        self.right_panel = self.build_inspector()
        rc_lay.addWidget(self.right_panel, 1)
        self.right_card.hide()
        self._insp_defaults = False                 # інспектор відкрито для «налаштувань нових плашок»
        self._insp_open = False                     # інспектор відкрито вибором на таймлайні

        self.k_fast = QCheckBox("Швидке прев'ю (легкі проксі)", self._hidden); self.k_fast.setChecked(True)
        self.k_fast.toggled.connect(self.on_fast_toggled)

        body.addWidget(self.right_card)
        root_lay.addLayout(body, 1)
        root_lay.addWidget(self.tl_wrap)
        self.setCentralWidget(root)
        self.set_empty_state(True)

    def set_empty_state(self, empty: bool):
        """Без відео в центрі лише зона перетягування: прев'ю, рядок керування й таймлайн сховані, Експорт вимкнено."""
        self._empty = empty
        self.empty_drop_lbl.setVisible(empty)
        self.view.setVisible(not empty)
        self.ctrl_row.setVisible(not empty)
        self.tl_wrap.setVisible(not empty and self.btn_tl_toggle.isChecked())
        self.btn_export.setEnabled(not empty)
        if empty:
            self.pause_badge.hide()

    def set_left_collapsed(self, on: bool, save: bool = True):
        """Ліва колонка: повна (220 px, «Плашки | Відео») або вузька смужка мініатюр плашок (Ctrl+B)."""
        self._left_collapsed = bool(on)
        self.left_panel.setVisible(not on)
        self.left_rail.setVisible(on)
        self.left_card.setFixedWidth(RAIL_W if on else LEFT_W)
        if on:
            self.refresh_rail()
        if save:
            self._save_state()

    def refresh_rail(self):
        """Мініатюри плашок у згорнутій колонці (поточна — з акцентною рамкою) і лічильник відео."""
        if not hasattr(self, "rail_list"):
            return
        self.rail_list.blockSignals(True); self.rail_list.clear()
        for p in self.library.profiles.values():
            it = QListWidgetItem(self._profile_icon(p), "")
            it.setData(Qt.ItemDataRole.UserRole, p.id); it.setToolTip(p.name)
            it.setSizeHint(QSize(RAIL_ICON + 8, RAIL_ICON + 8))
            self.rail_list.addItem(it)
            if p.id == self.current_profile_id:
                self.rail_list.setCurrentItem(it)
        self.rail_list.blockSignals(False)
        n = len(self._video_queue) if len(self._video_queue) > 1 else (1 if self.orig_video else 0)
        self.btn_rail_videos.setText(f"🎞 {n}")
        self.btn_rail_videos.setToolTip(f"Відео: {n} — розгорнути список" if n else "Відео ще немає")

    def _on_rail_selected(self, cur, _prev=None):
        """Клік по мініатюрі — те саме, що клік по картці в повній колонці."""
        if cur is None:
            return
        pid = cur.data(Qt.ItemDataRole.UserRole)
        for i in range(self.profile_list.count()):
            it = self.profile_list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == pid:
                self.profile_list.setCurrentItem(it)
                break

    def show_left_page(self, i: int):
        """Ліва колонка: 0 — плашки, 1 — відео (черга)."""
        self.left_stack.setCurrentIndex(i)
        (self.btn_seg_videos if i else self.btn_seg_banners).setChecked(True)
        self._sync_queue_clear_btn()

    def _sync_queue_clear_btn(self):
        n = len(self._video_queue)
        self.btn_q_clear.setVisible(n > 1 and self.left_stack.currentIndex() == 1)
        self.btn_q_clear.setToolTip(f"Прибрати всі відео з черги ({n}). Файли на диску не видаляються. Ctrl+Z — повернути")

    def set_controls_dim(self, dim: bool):
        """Рядок керування під кадром: ≈60 % непрозорості, поки миша не над прев'ю (на весь екран — завжди видно)."""
        if getattr(self, "_preview_fs", False):
            dim = False
        self._ctrl_fx.setOpacity(CTRL_DIM if dim else 1.0)

    def build_inspector(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(10)

        # Заголовок: назва плашки (і що саме вибрано) + ✕ — зняти вибір і сховати панель
        self.insp_head = QWidget(); hrow = QHBoxLayout(self.insp_head); hrow.setContentsMargins(0, 0, 0, 0); hrow.setSpacing(6)
        htxt = QVBoxLayout(); htxt.setSpacing(1)
        self.lbl_param_info = QLabel("Виберіть плашку на таймлайні")      # «ПРОФІЛЬ · поява N з M»
        self.lbl_param_info.setWordWrap(True); self.lbl_param_info.setObjectName("insp_title")
        self.lbl_sel_sub = QLabel(""); self.lbl_sel_sub.setObjectName("dim"); self.lbl_sel_sub.setWordWrap(True)
        htxt.addWidget(self.lbl_param_info); htxt.addWidget(self.lbl_sel_sub)
        self.btn_insp_close = QPushButton("✕"); self.btn_insp_close.setObjectName("ghost"); self.btn_insp_close.setFixedSize(28, 28)
        self.btn_insp_close.setToolTip("Закрити (Esc)"); self.btn_insp_close.setAccessibleName("Закрити панель")
        self.btn_insp_close.setStyleSheet("padding:0;")
        self.btn_insp_close.clicked.connect(self.close_inspector)
        hrow.addLayout(htxt, 1); hrow.addWidget(self.btn_insp_close, 0, Qt.AlignmentFlag.AlignTop)
        v.addWidget(self.insp_head)

        self.c_mode = QComboBox(); self.c_mode.addItem("A · Pause Banner", PAUSE); self.c_mode.addItem("B · Overlay Banner", OVERLAY)
        self.c_prof = QComboBox()
        from .common import DurationField, TimeSpin, segmented
        self.s_start = TimeSpin(0, 36000, 0.1)
        self.s_start.setKeyboardTracking(False)      # Overlay обрізається кінцем відео — лише за остаточним числом
        # Довжина появи ≤ довжини кліпу плашки: поле + пресети + «Макс» + повзунок (core.timing.clip_play_length)
        self.dur_field = DurationField(5.0, decimals=2, embed_spin=False,
                                       hint_cb=lambda m: self.statusBar().showMessage(m, 4000))
        self.s_dur = self.dur_field.spin
        # Режим — два перемикачі замість списку (список лишається прихованим джерелом значення)
        self.seg_mode, self._set_seg_mode = segmented([("Pause", 0), ("Overlay", 1)],
                                                      lambda i: self.c_mode.setCurrentIndex(i), obj="segbig")
        self.c_mode.setParent(self.seg_mode); self.c_mode.hide()
        self.c_mode.currentIndexChanged.connect(lambda i: self._set_seg_mode(i))
        self._set_seg_mode(0)
        self.k_audio = QCheckBox("Звук банера")
        self.s_rot = spin(-180, 180, 1, 1, "°"); self.s_rot.setToolTip("Поворот плашки")      # вкладка «Ефекти»

        # --- проста сторінка: режим, старт, тривалість, «Ефекти, ключ, обрізка ›», «так само всюди», підказка ---
        self.insp_simple = QWidget(); sv = QVBoxLayout(self.insp_simple); sv.setContentsMargins(0, 0, 0, 0); sv.setSpacing(12)
        sv.addWidget(self.seg_mode)
        times = QWidget(); self._times_w = times; tg = QGridLayout(times); tg.setContentsMargins(0, 0, 0, 0)
        tg.setHorizontalSpacing(10); tg.setVerticalSpacing(8); tg.setColumnStretch(1, 1)
        l1 = QLabel("Старт"); l1.setObjectName("dim"); l2 = QLabel("Тривалість"); l2.setObjectName("dim")
        self.s_start.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.s_dur.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tg.addWidget(l1, 0, 0); tg.addWidget(self.s_start, 0, 1)
        tg.addWidget(l2, 1, 0); tg.addWidget(self.s_dur, 1, 1)
        tg.addWidget(self.dur_field, 2, 0, 1, 2)
        sv.addWidget(times)
        self.b_insp_more = QPushButton("Ефекти, ключ, обрізка  ›"); self.b_insp_more.setObjectName("link")
        self.b_insp_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_insp_more.clicked.connect(lambda: self.show_inspector_page(1))
        sv.addWidget(self.b_insp_more, 0, Qt.AlignmentFlag.AlignLeft)

        # Картка «так само всюди»: лише після змін вибраної появи → усі появи профілю / лише це відео / скасувати
        self.apply_card = QFrame(); self.apply_card.setObjectName("apply_card")
        ac = QVBoxLayout(self.apply_card); ac.setContentsMargins(10, 9, 10, 10); ac.setSpacing(6)
        self.lbl_apply = QLabel("Зараз змінюється лише ця поява. Хочеш так само всюди?"); self.lbl_apply.setWordWrap(True)
        self.lbl_apply.setStyleSheet("color:#d6d3e0; background:transparent; border:0;")
        self.b_apply_all = QPushButton("Застосувати до всіх появ"); self.b_apply_all.setObjectName("primary")
        self.b_apply_all.setToolTip("Позиція, розмір, режим, тривалість і ефекти цієї появи — для всіх появ цієї плашки "
                                    "на всіх відео пачки; також стануть типовими для нових появ")
        self.b_apply_video = QPushButton("Лише на цьому відео"); self.b_apply_video.setObjectName("ghost")
        self.b_apply_video.setToolTip("Те саме, але лише для появ цієї плашки на поточному відео")
        self.b_revert = QPushButton("Скасувати зміни"); self.b_revert.setObjectName("ghost")
        self.b_revert.setToolTip("Повернути вибрані появи такими, якими вони були, коли ви їх вибрали")
        self.b_apply_all.clicked.connect(lambda: self.apply_selection_to_profile(all_videos=True))
        self.b_apply_video.clicked.connect(lambda: self.apply_selection_to_profile(all_videos=False))
        self.b_revert.clicked.connect(self.revert_selection_changes)
        # вузька панель: кнопки не розпирають інспектор (довга назва профілю скорочується в тексті кнопки)
        for b in (self.b_apply_all, self.b_apply_video, self.b_revert):
            b.setMinimumWidth(0); b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        ac.addWidget(self.lbl_apply); ac.addWidget(self.b_apply_all)
        ac.addWidget(self.b_apply_video); ac.addWidget(self.b_revert)
        sv.addWidget(self.apply_card)
        self.lbl_drag_hint = QLabel("Позиція й розмір — тягніть на кадрі"); self.lbl_drag_hint.setObjectName("dim")
        self.lbl_drag_hint.setWordWrap(True)
        sv.addWidget(self.lbl_drag_hint)
        sv.addStretch(1)

        # --- детальна сторінка: «‹ Назад» + вкладки Поява / Ключ / Ефекти (усе, що було в інспекторі) ---
        self.g_place = QWidget(); f = QFormLayout(self.g_place); f.setContentsMargins(0, 0, 0, 0); f.setSpacing(6)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignLeft); f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        # Позиція й розмір — лише перетягуванням на кадрі; тут дві дії для вибору
        self.lbl_pos_hint = QLabel("Положення й розмір — тягніть плашку на кадрі (колесо миші — розмір).")
        self.lbl_pos_hint.setObjectName("dim"); self.lbl_pos_hint.setWordWrap(True)
        pos_row = QWidget(); self._pos_row = pos_row; ph = QHBoxLayout(pos_row); ph.setContentsMargins(0, 0, 0, 0); ph.setSpacing(6)
        self.b_center = QPushButton("Центрувати"); self.b_center.setObjectName("small")
        self.b_center.setToolTip("Поставити вибрані плашки в центр кадру (розмір не змінюється)")
        self.b_reset_pos = QPushButton("Скинути позицію"); self.b_reset_pos.setObjectName("small")
        self.b_reset_pos.setToolTip("Позиція й розмір — як збережено в профілі плашки")
        self.b_center.clicked.connect(self.center_selection); self.b_reset_pos.clicked.connect(self.reset_selection_position)
        ph.addWidget(self.b_center); ph.addWidget(self.b_reset_pos); ph.addStretch(1)
        self.c_prof.setParent(self.g_place); self.c_prof.hide(); self._form_place = f   # профіль видно в заголовку
        f.addRow(self.k_audio)
        f.addRow(self.lbl_pos_hint)
        f.addRow(pos_row)
        self.b_edit_ban = QPushButton("Обрізка та швидкість…"); self.b_edit_ban.setIcon(ico_trim())
        self.b_edit_ban.setObjectName("accent_soft")
        self.b_edit_ban.setMinimumWidth(0)
        self.b_edit_ban.clicked.connect(self.open_banner_editor)
        f.addRow(self.b_edit_ban)
        fp = f
        # --- вкладка «Ефекти» ---
        self.g_fx = QWidget(); f = QFormLayout(self.g_fx); f.setContentsMargins(0, 0, 0, 0); f.setSpacing(6)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignLeft); f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.c_anim = QComboBox()
        self.c_anim.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.c_anim.setMinimumContentsLength(10)
        self.c_anim.addItem("Без анімації", "none")
        self.c_anim.addItem("Плавне з'явлення (Fade)", "fade")
        self.c_anim.addItem("Випливання (Slide-Up)", "slide_up")
        self.c_anim.addItem("Зверху вниз (Slide-Down)", "slide_down")
        self.c_anim.addItem("Легкий Pop-In", "pop")
        self.s_anim_dur = spin(0.05, 2.0, 0.05, 2, " с")
        self.chips_anim, self._set_chips_anim = segmented(
            [("Немає", 0), ("Fade", 1), ("Slide ↑", 2), ("Slide ↓", 3), ("Pop", 4)],
            lambda i: self.c_anim.setCurrentIndex(i), obj="chip")
        self.chips_anim.layout().setSpacing(4)
        self.c_anim.setParent(self.chips_anim); self.c_anim.hide()
        self.c_anim.currentIndexChanged.connect(lambda i: self._set_chips_anim(i))
        self._set_chips_anim(0)
        la = QLabel("АНІМАЦІЯ ПОЯВИ"); la.setObjectName("h"); f.addRow(la)
        f.addRow(self.chips_anim)
        f.addRow("Тривалість:", self.s_anim_dur)
        ld = QLabel("ФОН ПІД ЧАС ПЛАШКИ"); ld.setObjectName("h"); f.addRow(ld)

        self.sl_dim = QSlider(Qt.Orientation.Horizontal); self.sl_dim.setRange(0, 80); self.sl_dim.setMinimumWidth(60)
        self.sb_dim = QSpinBox(); self.sb_dim.setRange(0, 80); self.sb_dim.setSuffix(" %"); self.sb_dim.setFixedWidth(54)
        self.s_dim_fade = spin(0.0, 2.0, 0.05, 2, " с")
        dim_row = QWidget(); dh = QHBoxLayout(dim_row); dh.setContentsMargins(0, 0, 0, 0); dh.setSpacing(4)
        dh.addWidget(self.sl_dim, 1); dh.addWidget(self.sb_dim)
        f.addRow("Затемнення:", dim_row)
        f.addRow("Перехід:", self.s_dim_fade)

        self.k_bg_zoom = QCheckBox("Увімкнути")
        self.k_bg_zoom.setToolTip("Плавне наближення замороженого фону під час Pause (Freeze-Frame Motion)")
        self.s_bg_zoom = spin(1.0, 15.0, 0.5, 1, " %")
        self.s_bg_zoom.setToolTip("Амплітуда мікро-зуму під час Pause")
        f.addRow("Мікро-зум:", self._pair(self.k_bg_zoom, self.s_bg_zoom))

        lr = QLabel("ПОВОРОТ"); lr.setObjectName("h"); f.addRow(lr)
        f.addRow("Поворот:", self.s_rot)
        self.s_fi, self.s_fo = spin(0, 10, 0.1, 2, " с"), spin(0, 10, 0.1, 2, " с")
        lf = QLabel("ПЛАВНІСТЬ"); lf.setObjectName("h"); f.addRow(lf)
        f.addRow("Fade In:", self.s_fi); f.addRow("Fade Out:", self.s_fo)
        del fp
        self.lbl_key_h = QLabel("ХРОМАКЕЙ"); self.lbl_key_h.setObjectName("h")
        self.g_key = QWidget(); kv = QVBoxLayout(self.g_key); kv.setContentsMargins(0, 0, 0, 0); kv.setSpacing(5)
        head = QHBoxLayout(); self.k_key = QCheckBox("Увімкнути"); self.k_key.setStyleSheet("font-weight:600")
        self.b_reset = QToolButton(); self.b_reset.setText("⟲"); self.b_reset.setToolTip("Скинути хромакей")
        head.addWidget(self.k_key); head.addStretch(); head.addWidget(self.b_reset); kv.addLayout(head)
        pip = QHBoxLayout(); self.b_pip = QToolButton(); self.b_pip.setText("✎ Піпетка"); self.b_pip.setCheckable(True)
        self.sw = QPushButton(); self.sw.setFixedSize(32, 22); self.sw.setEnabled(False); self.lbl_hex = QLabel("#00FF00")
        pip.addWidget(self.b_pip); pip.addWidget(self.sw); pip.addWidget(self.lbl_hex); pip.addStretch(); kv.addLayout(pip)
        self.lbl_hint = QLabel("Тягніть банер у прев'ю (магніт до центру), коліщатко — розмір."); self.lbl_hint.setWordWrap(True); self.lbl_hint.setObjectName("dim")
        kv.addWidget(self.lbl_hint)
        self.sl_int, self.sb_int = self.slider_row(kv, "Інтенсивність"); self.sl_sh, self.sb_sh = self.slider_row(kv, "Тіні")
        self.k_check = QCheckBox("Перевірка ключа")
        self.k_check.setToolTip("Плашка в 100% розміру експорту на пурпурно-чорній шахівниці:\n"
                                "видно залишки зеленого й ореол на краях. Кадр рахується так само, як в експорті.")
        kv.addWidget(self.k_check)

        def page(*widgets):
            pw = QWidget(); pl = QVBoxLayout(pw); pl.setContentsMargins(0, 2, 4, 2); pl.setSpacing(8)
            for wd in widgets: pl.addWidget(wd)
            pl.addStretch()
            sc = QScrollArea(); sc.setWidget(pw); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            return sc
        self.insp_tabs = QTabWidget(); self.insp_tabs.setObjectName("inspector"); self.insp_tabs.setDocumentMode(True)
        self.g_newdef = self.build_new_defaults()
        self.lbl_insp_empty = QLabel("Додайте плашку: «Нова плашка» зліва або перетягніть файл.")
        self.lbl_insp_empty.setObjectName("dim"); self.lbl_insp_empty.setWordWrap(True)
        self.insp_tabs.addTab(page(self.g_place, self.g_newdef, self.lbl_insp_empty), "Поява")
        self.insp_tabs.addTab(page(self.lbl_key_h, self.g_key), "Ключ")
        self.insp_tabs.addTab(page(self.g_fx), "Ефекти")

        self.insp_full = QWidget(); fv = QVBoxLayout(self.insp_full); fv.setContentsMargins(0, 0, 0, 0); fv.setSpacing(6)
        self.b_insp_back = QPushButton("‹  Назад"); self.b_insp_back.setObjectName("link")
        self.b_insp_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_insp_back.clicked.connect(lambda: self.show_inspector_page(0))
        fv.addWidget(self.b_insp_back, 0, Qt.AlignmentFlag.AlignLeft); fv.addWidget(self.insp_tabs, 1)

        self.insp_stack = QStackedWidget()
        self.insp_stack.addWidget(self.insp_simple); self.insp_stack.addWidget(self.insp_full)
        v.addWidget(self.insp_stack, 1)

        self.c_mode.currentIndexChanged.connect(lambda: self.set_placement_attr("mode", self.c_mode.currentData()))
        self.c_prof.currentIndexChanged.connect(lambda: self.set_placement_attr("profile_id", self.c_prof.currentData()))
        self.s_start.valueChanged.connect(lambda x: self.set_placement_attr("start", x)); self.s_dur.valueChanged.connect(lambda x: self.set_placement_attr("duration", x))
        self.k_audio.toggled.connect(lambda x: self.set_placement_attr("audio", x))
        self.s_fi.valueChanged.connect(lambda x: self.set_scoped("fade_in", x)); self.s_fo.valueChanged.connect(lambda x: self.set_scoped("fade_out", x))
        self.s_rot.valueChanged.connect(lambda x: self.set_scoped("rotation", x))
        self.c_anim.currentIndexChanged.connect(lambda: self.set_scoped("anim_type", self.c_anim.currentData()))
        self.s_anim_dur.valueChanged.connect(lambda x: self.set_scoped("anim_dur", x))
        self.sl_dim.valueChanged.connect(lambda x: self.set_scoped("bg_dim", x))
        self.sb_dim.valueChanged.connect(lambda x: self.set_scoped("bg_dim", x))
        self.s_dim_fade.valueChanged.connect(lambda x: self.set_scoped("bg_dim_fade", x))
        self.k_bg_zoom.toggled.connect(lambda x: (self.set_scoped("bg_zoom", x), self.s_bg_zoom.setEnabled(x)))
        self.s_bg_zoom.valueChanged.connect(lambda x: self.set_scoped("bg_zoom_pct", x))
        self.k_key.toggled.connect(lambda x: self.set_profile_attr("key_enabled", x))
        self.b_pip.toggled.connect(self.toggle_eyedrop); self.b_reset.clicked.connect(self.reset_key)
        self.k_check.toggled.connect(self.key_check.set_on)
        self.sl_int.valueChanged.connect(lambda x: self.set_profile_attr("intensity", x)); self.sb_int.valueChanged.connect(lambda x: self.set_profile_attr("intensity", x))
        self.sl_sh.valueChanged.connect(lambda x: self.set_profile_attr("shadows", x)); self.sb_sh.valueChanged.connect(lambda x: self.set_profile_attr("shadows", x))

        return w

    # --- показ / приховування інспектора ---
    def show_inspector_page(self, i: int):
        """0 — проста сторінка (режим, старт, тривалість); 1 — вкладки Поява / Ключ / Ефекти."""
        self.insp_stack.setCurrentIndex(i)

    def open_new_defaults(self):
        """ПКМ по картці → «Налаштування нових появ…»: інспектор без вибору, вкладка «Поява»."""
        self._insp_defaults = True
        self.selected_id = None
        self.refresh_all()
        self.show_inspector_page(1); self.insp_tabs.setCurrentIndex(0)

    # Інспектор відкривається ЛИШЕ вибором на таймлайні. Клік / перетягування / масштаб плашки в прев'ю лише
    # вибирає й рухає її (у пачці плашку підлаштовують на кожному відео — панель не має виїжджати).
    # Уже відкрита панель лишається і йде за вибором; зняття вибору (і перехід до іншого відео) її закриває.
    def select_from_timeline(self, pid):
        self._insp_open = bool(pid)
        self.select_placement(pid)

    def select_many_from_timeline(self, ids, primary=None):
        self._insp_open = bool(ids)
        self.select_many(ids, primary)

    def close_inspector(self):
        self._insp_defaults = False
        if self.selected_id:
            self.select_placement(None)
        else:
            self.sync_inspector_visible()

    def sync_inspector_visible(self):
        """Панель видно, лише коли вибрано появу (або відкрито налаштування нових плашок); на весь екран — ні."""
        if getattr(self, "_preview_fs", False):
            return
        has_sel = bool(self.selected_id) and self.selected_id != GHOST and bool(self.placement_by_id(self.selected_id))
        if has_sel and self._insp_defaults:
            self._insp_defaults = False
            self.show_inspector_page(0)              # з налаштувань нових плашок — до вибраної появи
        if not has_sel:
            self._insp_open = False
        want = (has_sel and getattr(self, "_insp_open", False)) or self._insp_defaults
        if want == self.right_card.isVisible():
            return
        if want:
            if not self._insp_defaults:
                self.show_inspector_page(0)
            self.right_card.setMaximumWidth(0); self.right_card.show()
            anim = QPropertyAnimation(self.right_card, b"maximumWidth", self)
            anim.setDuration(160); anim.setStartValue(0); anim.setEndValue(INSPECTOR_W)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
            self._insp_anim = anim
        else:
            self.right_card.hide(); self.right_card.setMaximumWidth(INSPECTOR_W)

    def build_new_defaults(self):
        """«Поява», коли на таймлайні нічого не вибрано: налаштування профілю для нових плашок
        (режим, тривалість, таймінги, позиція). Наявні появи не змінюються."""
        from .common import segmented
        from .common import ElideLabel
        # Сітка як у вкладці «Ефекти»: колонка підписів однакової ширини, поля на всю другу колонку
        w = QWidget(); g = QGridLayout(w); g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(8); g.setVerticalSpacing(6); g.setColumnStretch(1, 1)
        self.seg_nd_mode, self._set_nd_mode = segmented([("Pause", PAUSE), ("Overlay", OVERLAY)],
                                                        lambda v: self.set_new_default("auto_mode", v), obj="segbig")
        g.addWidget(self.seg_nd_mode, 0, 0, 1, 2)
        self.s_nd_dur = spin(0.2, 3600, 0.5, 2, " с")
        self.s_nd_start = spin(0, 36000, 0.5, 2, " с")
        self.s_nd_interval = spin(0.5, 3600, 0.5, 1, " с")
        self.s_nd_interval.setToolTip("Від початку однієї появи до початку наступної")
        grow = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for sp in (self.s_nd_dur, self.s_nd_start, self.s_nd_interval):
            sp.setSizePolicy(grow); sp.setMinimumWidth(0)
        self.lbl_nd_times = QLabel(""); self.lbl_nd_times.setObjectName("dim"); self.lbl_nd_times.setWordWrap(True)
        self.lbl_nd_pos = ElideLabel(""); self.lbl_nd_pos.setMinimumHeight(self.s_nd_dur.sizeHint().height())
        self.b_nd_reset_pos = QPushButton("Скинути позицію"); self.b_nd_reset_pos.setObjectName("small")
        self.b_nd_reset_pos.setToolTip("Нові плашки стануть у типову позицію профілю (а не там, де була остання)")
        pos_btn = QWidget(); pb = QHBoxLayout(pos_btn); pb.setContentsMargins(0, 0, 0, 0)
        pb.addWidget(self.b_nd_reset_pos); pb.addStretch(1)
        rows = [("Тривалість:", self.s_nd_dur), ("Перша поява:", self.s_nd_start),
                ("Кожні:", self.s_nd_interval), ("Позиція:", self.lbl_nd_pos), ("", pos_btn)]
        for r, (title, field) in enumerate(rows, start=1):
            lb = QLabel(title); lb.setMinimumHeight(self.s_nd_dur.sizeHint().height())
            lb.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            g.addWidget(lb, r, 0); g.addWidget(field, r, 1)
        hint = QLabel("Зміни зберігаються в профіль і діють на нові плашки; наявні не змінюються. "
                      "Позицію бере остання змінена поява цієї плашки.")
        hint.setObjectName("dim"); hint.setWordWrap(True)
        g.addWidget(self.lbl_nd_times, len(rows) + 1, 0, 1, 2)
        g.addWidget(hint, len(rows) + 2, 0, 1, 2)
        self.s_nd_dur.valueChanged.connect(lambda x: self.set_new_default("default_duration", x))
        self.s_nd_start.valueChanged.connect(lambda x: self.set_new_default("auto_start", x))
        self.s_nd_interval.valueChanged.connect(lambda x: self.set_new_default("auto_interval", x))
        self.b_nd_reset_pos.clicked.connect(self.reset_new_default_position)
        return w

    @staticmethod
    def _pair(a, b):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
        h.addWidget(a); h.addWidget(b); return w

    def slider_row(self, layout, title):
        layout.addWidget(QLabel(title)); row = QHBoxLayout()
        sl = QSlider(Qt.Orientation.Horizontal); sl.setRange(0, 100); sb = QSpinBox(); sb.setRange(0, 100); sb.setFixedWidth(52)
        row.addWidget(sl, 1); row.addWidget(sb); layout.addLayout(row); return sl, sb

