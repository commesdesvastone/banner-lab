"""Головне вікно BANNER LAB: складання з модулів mw_*.py, стан інтерфейсу, компактний режим, закриття."""
import os
import threading
from PySide6.QtCore import Qt, QTimer, QElapsedTimer, QObject, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QPen, QIcon, QPixmap, QPainter, QBrush
from PySide6.QtWidgets import (QMainWindow, QGraphicsScene, QGraphicsLineItem, QGraphicsRectItem,
                               QStatusBar)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem

from core.models import Project, Placement, PAUSE, OVERLAY
from core.store import Library, load_ui_state, save_ui_state
from .preview import PreviewView, BannerLayer, SafeZoneOverlay
from .editor_api import EditorContext, EditorBus, connect_editor_bus
from .dialogs import show_notice, ask_confirm
from core.updater import DEFAULT_REPO
from core.applog import get_logger
from .proxy import ProxyManager
from .common import GHOST
from .icons import ico_fullscreen
from .mw_build import BuildMixin
from .mw_library import LibraryMixin
from .mw_queue import QueueMixin
from .mw_project import ProjectMixin
from .mw_playback import PlaybackMixin
from .mw_inspector import InspectorMixin
from .mw_actions import ActionsMixin


_log = get_logger(__name__)


class MainWindow(BuildMixin, LibraryMixin, QueueMixin, ProjectMixin, PlaybackMixin, InspectorMixin, ActionsMixin, QMainWindow):
    # Вибір появ: selected_id — головна (її показує інспектор), selected_ids — усі вибрані (мультивибір на
    # таймлайні: Ctrl/Shift+клік, рамка, Ctrl+A). Присвоєння selected_id = X скидає вибір до однієї появи.
    @property
    def selected_id(self):
        return getattr(self, "_sel", None)

    @selected_id.setter
    def selected_id(self, v):
        self._sel = v
        self._multi = [v] if v else []

    @property
    def selected_ids(self) -> list:
        """Ідентифікатори вибраних появ поточного відео (головна — перша)."""
        ids = [i for i in getattr(self, "_multi", []) if self.placement_by_id(i)]
        return ids

    def set_selection(self, ids, primary=None):
        ids = [i for i in dict.fromkeys(ids) if i and self.placement_by_id(i)]
        primary = primary if primary in ids else (ids[0] if ids else None)
        self.selected_id = primary
        if primary:
            self._multi = [primary] + [i for i in ids if i != primary]

    def selected_placements(self) -> list:
        return [p for p in (self.placement_by_id(i) for i in self.selected_ids) if p]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("BANNER LAB")
        _assets = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
        _ico = os.path.join(_assets, "banner_lab.ico")
        _png = os.path.join(_assets, "banner_lab.png")
        if os.path.exists(_ico):
            self.setWindowIcon(QIcon(_ico))
        elif os.path.exists(_png):
            self.setWindowIcon(QIcon(_png))
        else:
            pm = QPixmap(64, 64); pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QBrush(QColor("#ff2e63"))); p.setPen(Qt.PenStyle.NoPen); p.drawRoundedRect(2, 2, 60, 60, 16, 16)
            p.setBrush(QBrush(QColor("#ffffff"))); p.drawPolygon([
                __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(25, 19),
                __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(25, 45),
                __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(46, 32),
            ])
            p.end(); self.setWindowIcon(QIcon(pm))
        self.setMinimumSize(820, 560)
        self.resize(1280, 840)
        self._normal_size = self.size()
        self._compact = False
        self._slider_scrubbing = False
        self._video_queue = []
        self._queue_idx = -1
        self._queue_placements: dict[str, list[Placement]] = {}
        self._queue_cleared: set[str] = set()      # відео, з яких плашки видалено: експорт без плашок
        self._clipboard_pl = None
        self._silence_cache: dict[str, list[float]] = {}
        self._ban_dur_cache: dict[str, float] = {}
        self.setAcceptDrops(True)

        self._ui_state = load_ui_state()
        self.library, self.project, self.info = Library(), Project(), None
        self.project_path, self.dirty = None, False
        self.selected_id = None
        self.current_profile_id = self._ui_state.get("last_profile_id")
        self.mode_new = PAUSE; self.eyedrop = False; self._updating = False
        self.layers: dict[str, BannerLayer] = {}
        self.ghost = Placement(id=GHOST, mode=OVERLAY, duration=1e9)
        self._ghost_visible = False
        self._undo_stack, self._redo_stack = [], []
        self._histories: dict[str, tuple[list, list]] = {}   # історії undo/redo інших відео пачки
        self.done_pauses, self.pause_ctx = set(), None
        self.pause_clock = QElapsedTimer(); self.pause_timer = QTimer(singleShot=True); self.pause_timer.timeout.connect(self.end_pause)
        self._scrub_timer = QElapsedTimer(); self._scrub_timer.start()

        # --- прев'ю ---
        self.scene = QGraphicsScene(); self.video_item = QGraphicsVideoItem(); self.scene.addItem(self.video_item)
        guide_pen = QPen(QColor("#ff2e63"), 1.5, Qt.PenStyle.DashLine)
        guide_pen.setCosmetic(True)
        self.guide_v = QGraphicsLineItem(); self.guide_v.setPen(guide_pen); self.guide_v.setZValue(50); self.guide_v.hide()
        self.guide_h = QGraphicsLineItem(); self.guide_h.setPen(guide_pen); self.guide_h.setZValue(50); self.guide_h.hide()
        self.scene.addItem(self.guide_v); self.scene.addItem(self.guide_h)
        self.safe_zone = SafeZoneOverlay(); self.safe_zone.hide(); self.scene.addItem(self.safe_zone)
        self.bg_scrim = QGraphicsRectItem(); self.bg_scrim.setBrush(QBrush(QColor(0, 0, 0))); self.bg_scrim.setPen(Qt.PenStyle.NoPen); self.bg_scrim.setZValue(5); self.bg_scrim.hide(); self.scene.addItem(self.bg_scrim)

        self.main_player = QMediaPlayer(); self.main_audio = QAudioOutput(); self.main_player.setAudioOutput(self.main_audio)
        self.main_player.setVideoOutput(self.video_item)
        # прев'ю й таймлайн бачать вікно лише через вузький інтерфейс (ui/editor_api.py)
        self.editor_ctx = EditorContext(self); self.editor_bus = EditorBus(self)
        connect_editor_bus(self.editor_bus, self)
        self.view = PreviewView(self.scene)
        self.view.backgroundClicked.connect(lambda: None if self.eyedrop else self.toggle_play())
        self.view.dragEntered.connect(self.on_view_drag)      # відео-файли і картки плашок (ЛКМ)
        self.view.dragLeft.connect(lambda: self.drop_overlay.stop() if getattr(self, "drop_overlay", None) else None)
        self.view.dropped.connect(self.on_view_drop)
        self.main_player.mediaStatusChanged.connect(self.on_media_status)
        self.video_item.nativeSizeChanged.connect(lambda _: self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio) if not self.scene.sceneRect().isEmpty() else None)
        self._preroll = False
        self._sig = None; self.orig_video = ""
        self.proxies = ProxyManager(); self.proxies.ready.connect(self.on_proxy_ready)
        self.setStatusBar(QStatusBar()); self.proxies.status.connect(lambda m: self.statusBar().showMessage(m))

        class _ThumbSig(QObject):
            done = Signal(object, str)
        self._thumb_sig = _ThumbSig(self); self._thumb_sig.done.connect(self._on_thumb_ready)

        class _AutoSig(QObject):
            done = Signal(object)
        self._auto_sig = _AutoSig(self); self._auto_sig.done.connect(self._on_auto_banner)
        self._auto_banner_busy = False
        self._thumbs: dict = {}; self._thumb_pending: set = set(); self._icon_cache: dict = {}
        self._lib_save_timer = QTimer(self); self._lib_save_timer.setSingleShot(True); self._lib_save_timer.setInterval(400)
        self._lib_save_timer.timeout.connect(lambda: self.library.save())
        from .quick_export import QuickExport
        self._quick_export = QuickExport(self)
        self.build_ui()
        self._quick_export.progress.connect(self._on_quick_progress)
        self._quick_export.done.connect(self._on_quick_done)
        from PySide6.QtWidgets import QPushButton
        self.btn_open_out = QPushButton("Відкрити папку"); self.btn_open_out.setObjectName("ghost")
        self.btn_open_out.clicked.connect(self.open_export_folder); self.btn_open_out.hide()
        self.statusBar().addPermanentWidget(self.btn_open_out)
        self.timer = QTimer(self); self.timer.setInterval(33); self.timer.timeout.connect(self.tick); self.timer.start()
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self.toggle_play)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self, activated=self.delete_selected)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+C"), self, activated=self.copy_selected)
        QShortcut(QKeySequence("Ctrl+V"), self, activated=self.paste_placement)
        QShortcut(QKeySequence("Ctrl+A"), self, activated=self.select_all_placements)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.open_video)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save_project)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.export_quick)

        self.refresh_profiles()
        self.refresh_all()

        if self._ui_state.get("safe_zone", False):
            self.btn_safe_zone.setChecked(True)
        tl_on = True                                   # редизайн: таймлайн завжди видимий
        self.btn_tl_toggle.setChecked(tl_on); self.toggle_timeline(tl_on)

        from core.settings import load_settings, launch_compact
        self._settings = load_settings()
        if launch_compact(self._settings, self._ui_state.get("compact", True)):   # Налаштування → «Запуск програми»
            self.btn_compact.setChecked(True)
            self.toggle_compact(True)

        self._last_update_res = None
        class _UpdSig(QObject):
            done = Signal(object)
        self._upd_sig = _UpdSig(self)
        self._upd_sig.done.connect(self._on_silent_update)
        if self._settings.get("auto_update_check", True):        # Налаштування → Загальне
            QTimer.singleShot(1500, self.check_updates_silent)
        # автозбереження (інтервал — Налаштування → Загальне; лише якщо є незбережені зміни) і відновлення після збою
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._autosave)
        QTimer.singleShot(700, self._offer_recovery)
        from core.watchdog import Watchdog         # зависання інтерфейсу > 2 с → стек у журнал
        self._watchdog = Watchdog().start()
        self._wd_timer = QTimer(self); self._wd_timer.timeout.connect(self._watchdog.beat); self._wd_timer.start(500)
        self._upd_timer = QTimer(self); self._upd_timer.setInterval(6 * 60 * 60 * 1000)  # раз на 6 год (GitHub API: 60 запитів/год без токена)
        self._upd_timer.timeout.connect(self.check_updates_silent)
        self.apply_settings(self._settings)

    def _save_state(self):
        # оновлюємо, а не перезаписуємо: інші модулі (експорт, оновлення, останні проєкти) теж зберігають сюди
        self._ui_state.update({
            "compact": self._compact,
            "last_profile_id": self.current_profile_id,
            "safe_zone": self.btn_safe_zone.isChecked() if hasattr(self, "btn_safe_zone") else False,
            "timeline": self.btn_tl_toggle.isChecked() if hasattr(self, "btn_tl_toggle") else True,
        })
        self._ui_state.setdefault("github_repo", DEFAULT_REPO)
        save_ui_state(self._ui_state)

    def toggle_compact(self, on: bool):
        self._compact = on
        self.setProperty("compact", "true" if on else "false")
        self.style().unpolish(self); self.style().polish(self)
        rc_lay = self.right_card.layout()

        if on:
            self._normal_size = self.size()
            self.left_card.hide(); self.btn_exit_compact.show(); self.tools_col_set(False)
            self.lbl_info.hide(); self.lbl_hint.hide()
            for _w in (self.lbl_projname, self.lbl_saved): _w.hide()
            self.btn_play.setFixedSize(34, 34); self.btn_play.setStyleSheet("border-radius:17px;"); self.vol.setFixedWidth(48)
            self.right_panel.setParent(None)
            self.left_panel.setParent(None)
            self.compact_tabs.addTab(self.left_panel, "Профілі")
            self.compact_tabs.addTab(self.right_panel, "Параметри")
            self.compact_tabs.setCurrentIndex(0); self.left_panel.show(); self.right_panel.hide()
            self.compact_tabs.show()
            rc_lay.insertWidget(0, self.compact_tabs, 1)
            self.resize(900, 680)
        else:
            self.compact_tabs.hide()
            self.left_panel.setParent(None)
            self.right_panel.setParent(None)
            self.left_card.layout().addWidget(self.left_panel, 1)
            rc_lay.insertWidget(0, self.right_panel, 1)
            self.left_panel.show(); self.right_panel.show()
            self.left_card.show(); self.btn_exit_compact.hide(); self.tools_col_set(True)
            self.lbl_hint.show()
            self._adapt_header()
            self.btn_play.setFixedSize(38, 38); self.btn_play.setStyleSheet("border-radius:19px;"); self.vol.setFixedWidth(48)
            if self._normal_size.width() > 900:
                self.resize(self._normal_size)
        if hasattr(self, "act_compact"):
            self.act_compact.blockSignals(True); self.act_compact.setChecked(on); self.act_compact.blockSignals(False)
        self._save_state()

    def open_settings(self):
        """☰ → «Налаштування…» (Ctrl+,): одне окреме вікно з налаштуваннями програми.
        «Застосувати» і «OK» зберігають і одразу застосовують (apply_settings), «Скасувати» закриває без змін."""
        from .dialogs import SettingsDialog
        d = SettingsDialog(self)
        d.applied.connect(self.apply_settings)
        if d.exec():
            self.statusBar().showMessage("Налаштування збережено", 2500)

    def apply_settings(self, s: dict):
        """Застосувати налаштування програми без перезапуску (крім режиму запуску — він діє з наступного старту)."""
        from core.settings import apply_core_settings
        self._settings = dict(s)
        apply_core_settings(s)                       # хвіст Pause (core/timing) і апаратне прискорення (exporter)
        if hasattr(self, "k_fast") and self.k_fast.isChecked() != bool(s.get("fast_preview", True)):
            self.k_fast.setChecked(bool(s.get("fast_preview", True)))     # → on_fast_toggled
        sec = int(s.get("autosave_s", 60))
        if sec > 0:
            self._autosave_timer.start(sec * 1000)
        else:
            self._autosave_timer.stop()
        if s.get("auto_update_check", True):
            if not self._upd_timer.isActive():
                self._upd_timer.start()
        else:
            self._upd_timer.stop()
        if hasattr(self, "timeline"):
            self.timeline.update()                   # заборонена зона хвоста на таймлайні

    def tools_col_set(self, visible: bool):
        """Колонка Safe-zone / Fit / Прибрати біля прев'ю (у компактному режимі ховаємо — мало місця)."""
        for b in (self.btn_safe_zone, self.btn_fit, self.btn_clear_v):
            b.setVisible(visible)

    def set_preview_fullscreen(self, on: bool):
        """Прев'ю на весь екран. Це НЕ окреме вікно: ховаємо панелі навколо того самого QGraphicsView,
        тож плашка малюється один раз, тими ж шарами (BannerLayer) і редагується тим самим кодом."""
        if on == getattr(self, "_preview_fs", False):
            return
        self._preview_fs = on
        if on:
            others = [self._nav_top.itemAt(i).widget() for i in range(self._nav_top.count())]
            others += [self.queue_bar, self.left_card, self.right_card, self.tl_wrap, self.statusBar(), self.btn_clear_v]
            self._fs_hidden = [w for w in others if w is not None and w.isVisible()]
            for w in self._fs_hidden:
                w.hide()
            for b in (self.btn_safe_zone, self.btn_fit):
                b.show()
            self._fs_prev_state = self.windowState()
            self.phone_frame.setMaximumWidth(16777215)
            self.btn_fullscreen.setIcon(ico_fullscreen(True)); self.btn_fullscreen.setToolTip("Вийти з повного екрана (Esc / F)")
            self.showFullScreen()
        else:
            for w in getattr(self, "_fs_hidden", []):
                w.show()
            self._fs_hidden = []
            self.tools_col_set(not self._compact)
            self.phone_frame.setMaximumWidth(680)
            self.btn_fullscreen.setIcon(ico_fullscreen(False)); self.btn_fullscreen.setToolTip("На весь екран (F)")
            prev = getattr(self, "_fs_prev_state", Qt.WindowState.WindowNoState)
            if prev & Qt.WindowState.WindowMaximized:
                self.showMaximized()
            else:
                self.showNormal()
        if self.btn_fullscreen.isChecked() != on:
            self.btn_fullscreen.blockSignals(True); self.btn_fullscreen.setChecked(on); self.btn_fullscreen.blockSignals(False)
        QTimer.singleShot(60, self._fit_preview)

    def _fit_preview(self):
        if not self.scene.sceneRect().isEmpty():
            self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._adapt_header()

    def _adapt_header(self):
        """Вузьке вікно: спершу ховаємо назву проєкту, потім підписи другорядних кнопок (лишаються іконки)."""
        if not hasattr(self, "lbl_projname") or getattr(self, "_preview_fs", False):
            return                                   # на весь екран шапка прихована
        w = self.width()
        full = not self._compact
        self.lbl_projname.setVisible(full and w >= 1320)
        self.lbl_saved.setVisible(full and w >= 1420)
        self.btn_update.setText(getattr(self, "_upd_text", "Оновити") if w >= 1100 else "")

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_native_done", False):
            self._native_done = True
            from .winnative import apply_dark_titlebar
            apply_dark_titlebar(self)
            QTimer.singleShot(200, self._after_shown)

    def _after_shown(self):
        """Не потрібне для першого кадру вікна — після показу і у фоні: вибір кодера (пробні запуски FFmpeg),
        numpy для шарів прев'ю, модуль експорту."""
        def warm():
            import time as _t
            t0 = _t.perf_counter()
            try:
                import numpy  # noqa: F401
                from core.exporter import detect_best_encoder
                detect_best_encoder()
            except Exception:
                _log.warning("Фонова підготовка після старту не вдалася", exc_info=True)
            _log.info("Фонова підготовка (numpy, кодер): %.2f с", _t.perf_counter() - t0)
        threading.Thread(target=warm, name="warmup", daemon=True).start()

    def closeEvent(self, e):
        if self._quick_export.running():
            if not ask_confirm(self, "Вихід", "Іде експорт. Зупинити його й вийти?"):
                e.ignore(); return
            self._quick_export.cancel(); self._quick_export.wait(8000)
        if self.dirty and not ask_confirm(self, "Вихід", "Є незбережені зміни. Вийти без збереження?"):
            e.ignore(); return
        self._lib_save_timer.stop(); self._save_state(); self.library.save()
        from core import autosave
        autosave.clear()                     # нормальне закриття — відновлювати нічого
        e.accept()

    def _autosave(self):
        if not self.dirty or not (self.project.video_path or self.project.placements):
            return
        try:
            from core import autosave
            self.snapshot(); autosave.write(self.project, self.project_path)
        except Exception:
            pass

    def _offer_recovery(self):
        from core import autosave
        meta = autosave.pending()
        if not meta:
            return
        import time as _t
        when = _t.strftime("%d.%m %H:%M", _t.localtime(meta.get("saved_at", 0))) if meta.get("saved_at") else "?"
        name = os.path.basename(meta.get("original_path") or "") or "Новий проєкт"
        vid = os.path.basename(meta.get("video_path") or "")
        if not ask_confirm(self, "Відновити роботу?",
                           f"Програма минулого разу закрилася, не зберігши зміни.\n\n"
                           f"Проєкт: {name}\nВідео: {vid or '—'}\nПлашок: {meta.get('placements', 0)}\n"
                           f"Автозбереження: {when}\n\nВідновити?"):
            autosave.clear(); return
        try:
            pr = autosave.load()
        except Exception as ex:
            show_notice(self, "Відновлення", f"Не вдалося відновити: {ex}", "error"); autosave.clear(); return
        self.library.merge_missing(pr.profiles); self.refresh_profiles()
        placements = pr.placements
        if pr.video_path and os.path.exists(pr.video_path):
            self.load_video(pr.video_path)
        self.project = pr; self.project.placements = placements
        self.clamp_placements_to_clips()     # поява не довша за кліп плашки (без зациклення)
        self.project_path = meta.get("original_path") or None
        self.selected_id = None; self.dirty = True; self.refresh_all()
        self.statusBar().showMessage("Роботу відновлено з автозбереження — збережіть проєкт (Ctrl+S)", 8000)

