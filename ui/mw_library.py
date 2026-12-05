"""Бібліотека плашок: профілі, мініатюри, ШІ-фон, редактор обрізки.
(Частина MainWindow; методи працюють з тим самим self.)"""
import os
import threading
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPen, QIcon, QPixmap, QPainter
from PySide6.QtWidgets import (QListWidgetItem, QFileDialog,
                               QInputDialog, QMenu)

from core.models import PAUSE
from core.probe import probe
from .dialogs import BannerEditorDialog, BannerPlacementDialog, run_job, show_notice, ask_confirm
from .icons import ico_trash, ico_trim, ico_film
ADD_TILE = "__add_tile__"
from .common import VIDEO_FILTER


class LibraryMixin:
    def _thumb_icon(self, key, src, key_params=None, size=(96, 64), checker=True):
        path = self._thumbs.get(key)
        if path is None:
            if key not in self._thumb_pending and src and os.path.exists(src):
                self._thumb_pending.add(key)
                def run(k=key, sp=src, kp=key_params, w=size[0] * 2):
                    from core.thumbs import make_thumb
                    out = make_thumb(sp, width=w, key=kp)
                    self._thumb_sig.done.emit(k, out or "")
                threading.Thread(target=run, daemon=True).start()
            return ico_film()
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
        ai = getattr(p, "ai_bg_remove", False) and getattr(p, "ai_cutout_path", "") and os.path.exists(p.ai_cutout_path)
        src = p.ai_cutout_path if ai else p.path
        kp = None if (ai or not p.key_enabled) else (p.key_color, p.intensity, p.shadows)
        return self._thumb_icon(("prof", src, kp), src, kp)

    def _on_thumb_ready(self, key, path):
        self._thumb_pending.discard(key)
        self._thumbs[key] = path
        if key[0] == "prof":
            self.refresh_profiles()
        elif key[0] == "strip":
            if self.project.video_path == key[1]:
                self.timeline.set_strip(path or None)
        else:
            self._refresh_queue_ui()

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

    @staticmethod
    def _add_tile_icon():
        """Іконка плитки «Нова плашка»: пунктирна рамка з «+» (як у макеті)."""
        W, H = 96, 64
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
        m.addSeparator()
        a_ren = m.addAction("Перейменувати")
        a_dup = m.addAction("Дублювати")
        a_del = m.addAction(ico_trash(), "Видалити")
        act = m.exec(self.profile_list.mapToGlobal(pos))
        if act == a_add: self.add_placement()
        elif act == a_ed: self.open_banner_editor()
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
        if last:
            self.current_profile_id = last.id; self.selected_id = None
            self._save_state(); self.refresh_profiles(); self.refresh_all()
            self.statusBar().showMessage(f"Додано профіль «{last.name}»", 3000)

    def _banner_max_dur(self, prof) -> float:
        if not prof or not prof.path or not os.path.exists(prof.path):
            return 36000.0
        if prof.path not in self._ban_dur_cache:
            try:
                self._ban_dur_cache[prof.path] = max(0.2, probe(prof.path).duration)
            except Exception:
                self._ban_dur_cache[prof.path] = 36000.0
        raw = self._ban_dur_cache[prof.path]
        if raw >= 35999.0:
            return 36000.0
        eff = (raw - getattr(prof, "trim_start", 0.0) - getattr(prof, "trim_end", 0.0)) / max(0.25, getattr(prof, "speed", 1.0))
        return max(0.2, round(eff, 2))

    def open_banner_placement_preview(self):
        if not self.library.profiles:
            show_notice(self, "Прев'ю банера", "Спочатку додайте хоча б один профіль плашки.", "info")
            return
        bg_pm = None
        if self.info:
            try:
                bg_pm = self.view.grab()
            except Exception:
                bg_pm = None
        dlg = BannerPlacementDialog(self, self.library.profiles, self.current_profile_id, bg_pixmap=bg_pm)
        dlg.exec()
        if dlg.pid:
            self.current_profile_id = dlg.pid
        self.library.save()
        self.mark_dirty()
        self.refresh_profiles()
        self.refresh_all()

    def toggle_ai_bg(self):
        prof = self.cur_profile()
        if not prof or not os.path.exists(prof.path):
            show_notice(self, "ШІ-фон", "Спочатку виберіть існуючий профіль плашки.", "info")
            return
        if getattr(prof, "ai_bg_remove", False):
            prof.ai_bg_remove = False
            self.library.save(); self.mark_dirty()
            self.refresh_inspector(); self.rerender_layers()
            self.statusBar().showMessage(f"ШІ-видалення фону вимкнено для «{prof.name}»", 3000)
            return

        from core.ai_bg import has_rembg, install_rembg, remove_bg_ai
        if not has_rembg():
            if not ask_confirm(self, "ШІ-видалення фону",
                               "Для автоматичного видалення будь-якого фону потрібна ШІ-бібліотека rembg (+ ~180 МБ).\n\nВстановити її автоматично зараз?"):
                return
            run_job(self, "Встановлення ШІ-модуля", lambda prog, can: (prog(0.15, "Встановлення rembg[cpu] та onnxruntime…"), install_rembg(), prog(1.0, "Готово!")))
            import importlib; importlib.invalidate_caches()
            if not has_rembg():
                return

        if getattr(prof, "ai_cutout_path", "") and os.path.exists(prof.ai_cutout_path):
            prof.ai_bg_remove = True
            self.library.save(); self.mark_dirty()
            self.refresh_inspector(); self.rerender_layers()
            return

        res_holder = {}
        def job(progress, cancel):
            out = remove_bg_ai(prof.path, progress_cb=progress, cancel=cancel)
            res_holder["out"] = out
        run_job(self, "ШІ-видалення фону", job)
        if "out" in res_holder and os.path.exists(res_holder["out"]):
            prof.ai_cutout_path = res_holder["out"]
            prof.ai_bg_remove = True
            self.library.save(); self.mark_dirty()
            self.refresh_inspector(); self.rerender_layers()
            self.statusBar().showMessage(f"ШІ прибрав фон для «{prof.name}»", 3500)

    def open_banner_editor(self):
        prof = self.cur_profile()
        if not prof or not os.path.exists(prof.path):
            show_notice(self, "Плашка", "Спочатку виберіть існуючий профіль плашки.", "info"); return
        d = BannerEditorDialog(self, prof)
        if d.exec():
            self.library.save()
            self.mark_dirty(); self.rerender_layers()
            self.statusBar().showMessage(f"Збережено обрізку/швидкість для «{prof.name}»", 3000)

