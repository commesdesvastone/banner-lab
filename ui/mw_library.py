"""Бібліотека плашок: профілі, мініатюри, редактор обрізки.
(Частина MainWindow; методи працюють з тим самим self.)"""
import os
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPen, QIcon, QPixmap, QPainter
from PySide6.QtWidgets import (QListWidgetItem, QFileDialog,
                               QInputDialog, QMenu)

from core import bgpool
from core.models import PAUSE
from core.probe import probe
from core.timing import clip_play_length
from .dialogs import BannerEditorDialog, show_notice, ask_confirm
from .icons import ico_trash, ico_trim, ico_film
ADD_TILE = "__add_tile__"
from .common import VIDEO_FILTER
LIB_ICON = (152, 86)       # як у ui/mw_build.py: картка плашки в лівій колонці


class LibraryMixin:
    def _thumb_icon(self, key, src, key_params=None, size=(96, 64), checker=True):
        path = self._thumbs.get(key)
        if path is None:
            if key not in self._thumb_pending and src and os.path.exists(src):
                self._thumb_pending.add(key)
                def run(k=key, sp=src, kp=key_params, w=size[0] * 2):
                    from core.thumbs import make_thumb
                    out = None
                    try:
                        out = make_thumb(sp, width=w, key=kp)
                    finally:
                        self._thumb_sig.done.emit(k, out or "")
                bgpool.shared().submit(run)          # не більше 2 ffmpeg одночасно (див. core/bgpool.py)
            return ico_film()
        ck = (key, size, checker, path)
        if ck not in self._icon_cache:            # готова іконка: не перемальовувати на кожне оновлення списку
            self._icon_cache[ck] = self._render_thumb(path, size, checker)
        return self._icon_cache[ck]

    @staticmethod
    def _render_thumb(path, size, checker):
        W, H = size
        pm = QPixmap(W, H); pm.fill(QColor("#1a1822"))
        g = QPainter(pm)
        if checker:
            for yy in range(0, H, 8):
                for xx in range(0, W, 8):
                    if (xx // 8 + yy // 8) % 2: g.fillRect(xx, yy, 8, 8, QColor("#24212d"))
        if path:
            src_pm = QPixmap(path).scaled(W, H, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            g.drawPixmap((W - src_pm.width()) // 2, (H - src_pm.height()) // 2, src_pm)
        g.end()
        return QIcon(pm)

    def _profile_icon(self, p):
        src = p.path
        kp = (p.key_color, p.intensity, p.shadows) if p.key_enabled else None
        return self._thumb_icon(("prof", src, kp), src, kp, size=LIB_ICON)

    def _on_thumb_ready(self, key, path):
        self._thumb_pending.discard(key)
        self._thumbs[key] = path
        if key[0] == "prof":
            self.refresh_profiles()
        elif key[0] == "strip":
            if self.project.video_path == key[1]:
                self.timeline.set_strip(path or None)
        else:
            self._update_queue_icon(key[1])

    def refresh_profiles(self):
        cur = self.current_profile_id
        if cur and cur not in self.library.profiles:
            cur = next(iter(self.library.profiles), None); self.current_profile_id = cur
        self.profile_list.blockSignals(True); self.profile_list.clear()
        for p in self.library.profiles.values():
            mode_t = "Pause" if getattr(p, "auto_mode", PAUSE) == PAUSE else "Overlay"
            it = QListWidgetItem(self._profile_icon(p), f"{p.name}\n{mode_t} · {p.default_duration:g} с")
            it.setData(Qt.ItemDataRole.UserRole, p.id); it.setToolTip(p.path); self.profile_list.addItem(it)
            if p.id == cur: self.profile_list.setCurrentItem(it)
        add = QListWidgetItem(self._add_tile_icon(), "Нова плашка\n "); add.setData(Qt.ItemDataRole.UserRole, ADD_TILE)
        add.setToolTip("Додати плашку (відео з зеленим фоном) — або перетягніть файл сюди")
        add.setForeground(QColor("#8a8597"))
        self.profile_list.addItem(add)
        self.profile_list.blockSignals(False)
        self.c_prof.blockSignals(True); self.c_prof.clear()
        for p in self.library.profiles.values(): self.c_prof.addItem(p.name, p.id)
        self.c_prof.blockSignals(False)
        if hasattr(self, "empty_drop_lbl") and self.empty_drop_lbl.isVisible():
            self.empty_drop_lbl.refresh_cards()

    @staticmethod
    def _add_tile_icon():
        """Іконка плитки «Нова плашка»: пунктирна рамка з «+» (як у макеті)."""
        W, H = LIB_ICON
        pm = QPixmap(W, H); pm.fill(Qt.GlobalColor.transparent)
        g = QPainter(pm); g.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#3a3545"), 1.4, Qt.PenStyle.DashLine); pen.setDashPattern([4, 3])
        g.setPen(pen); g.setBrush(Qt.BrushStyle.NoBrush); g.drawRoundedRect(1, 1, W - 2, H - 2, 7, 7)
        g.setPen(QPen(QColor("#8a8597"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        g.drawLine(W // 2 - 8, H // 2, W // 2 + 8, H // 2); g.drawLine(W // 2, H // 2 - 8, W // 2, H // 2 + 8)
        g.end()
        return QIcon(pm)

    @staticmethod
    def _is_add_tile(item) -> bool:
        return item is not None and item.data(Qt.ItemDataRole.UserRole) == ADD_TILE

    def on_profile_context_menu(self, pos):
        it = self.profile_list.itemAt(pos)
        if not it or self._is_add_tile(it): return
        self.profile_list.setCurrentItem(it)
        m = QMenu(self)
        a_add = m.addAction("Додати на відео")
        a_ed = m.addAction(ico_trim(), "Обрізка та швидкість…")
        a_nd = m.addAction("Налаштування нових появ…")
        m.addSeparator()
        a_ren = m.addAction("Перейменувати")
        a_dup = m.addAction("Дублювати")
        a_del = m.addAction(ico_trash(), "Видалити профіль з бібліотеки")
        act = m.exec(self.profile_list.mapToGlobal(pos))
        if act == a_add: self.add_placement()
        elif act == a_ed: self.open_banner_editor()
        elif act == a_nd: self.open_new_defaults()
        elif act == a_ren: self.rename_profile()
        elif act == a_dup: self.duplicate_profile()
        elif act == a_del: self.delete_profile()

    def on_profile_selected(self, item, _prev=None):
        if self._is_add_tile(item):
            # плитка «＋ Нова плашка»: повертаємо виділення і відкриваємо вибір файлу
            self.profile_list.blockSignals(True); self.profile_list.setCurrentItem(_prev); self.profile_list.blockSignals(False)
            QTimer.singleShot(0, self.new_profile)
            return
        self.current_profile_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        self._save_state(); self.refresh_all()

    def new_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Відеобанер із зеленим фоном", "", VIDEO_FILTER)
        if not path: return
        name, ok = QInputDialog.getText(self, "Новий профіль", "Назва профілю:", text=Path(path).stem)
        if not ok: return
        p = self.library.add_profile(path, name.strip() or Path(path).stem)
        self.current_profile_id = p.id; self.selected_id = None
        self._save_state(); self.refresh_profiles(); self.refresh_all()

    def rename_profile(self):
        p = self.cur_profile()
        if not p: return
        name, ok = QInputDialog.getText(self, "Перейменувати", "Назва:", text=p.name)
        if ok and name.strip(): self.library.rename(p.id, name.strip()); self.refresh_profiles(); self.refresh_all()

    def duplicate_profile(self):
        if self.cur_profile():
            c = self.library.duplicate(self.current_profile_id); self.current_profile_id = c.id
            self._save_state(); self.refresh_profiles(); self.refresh_all()

    def delete_profile(self):
        p = self.cur_profile()
        if not p: return
        used = sum(1 for x in self.project.placements if x.profile_id == p.id)
        if not ask_confirm(self, "Видалити профіль", f"Видалити профіль «{p.name}»?" + (f"\nЙого {used} поя(в) у проєкті буде прибрано." if used else "")): return
        self.project.placements = [x for x in self.project.placements if x.profile_id != p.id]
        self.library.delete(p.id); self.current_profile_id = None; self.selected_id = None
        self._save_state(); self.refresh_profiles(); self.mark_dirty(); self.refresh_all()

    def add_profiles_from_paths(self, files: list[str]):
        last = None
        for path in files:
            last = self.library.add_profile(path, Path(path).stem)
            # нова відеоплашка: тривалість появи за замовчуванням = уся її довжина (зображення — як раніше)
            m = self._banner_max_dur(last)
            if m is not None and m > 0:
                last.default_duration = max(0.2, round(m, 2))
                self.library.save()
        if last:
            self.current_profile_id = last.id; self.selected_id = None
            self._save_state(); self.refresh_profiles(); self.refresh_all()
            self.statusBar().showMessage(f"Додано профіль «{last.name}»", 3000)

    def _banner_max_dur(self, prof) -> float | None:
        """Найбільша тривалість появи = довжина кліпу плашки (з обрізкою і швидкістю); None — без обмеження."""
        if not prof or not prof.path or not os.path.exists(prof.path):
            return None
        if prof.path not in self._ban_dur_cache:
            try:
                self._ban_dur_cache[prof.path] = probe(prof.path).duration
            except Exception:
                self._ban_dur_cache[prof.path] = 0.0
        return clip_play_length(self._ban_dur_cache[prof.path], prof.trim_start, prof.trim_end, prof.speed)

    def clamp_placements_to_clips(self) -> int:
        """Старі проєкти: поява довша за кліп плашки обрізається (плашки не зациклюються). Повертає кількість змін."""
        n = 0
        for pl in self.project.placements:
            m = self._banner_max_dur(self.profile_of(pl.profile_id))
            if m is not None and pl.duration > m + 1e-6:
                pl.duration = m; n += 1
        return n

    def open_banner_editor(self):
        prof = self.cur_profile()
        if not prof or not os.path.exists(prof.path):
            show_notice(self, "Плашка", "Спочатку виберіть існуючий профіль плашки.", "info"); return
        d = BannerEditorDialog(self, prof)
        if d.exec():
            self.library.save()
            self.mark_dirty(); self.rerender_layers()
            self.statusBar().showMessage(f"Збережено обрізку/швидкість для «{prof.name}»", 3000)

