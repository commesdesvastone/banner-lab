"""Проєкт і появи плашок: undo/redo, копіювання, додавання, збереження.
(Частина MainWindow; методи працюють з тим самим self.)"""
import copy
import os
from PySide6.QtWidgets import (QFileDialog,
                               QApplication)

from core.models import Project, Placement, new_id
from core.probe import find_speech_pauses
from core.pattern import auto_fill_profile
from .dialogs import AutoFillDialog, show_notice
from .common import GHOST


class ProjectMixin:
    def push_undo(self):
        self._undo_stack.append((copy.deepcopy(self.project.placements), self.selected_id))
        if len(self._undo_stack) > 50: self._undo_stack.pop(0)
        self._redo_stack.clear(); self._sync_undo_btns()

    def _sync_undo_btns(self):
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(bool(self._undo_stack))
            self.btn_redo.setEnabled(bool(self._redo_stack))

    def undo(self):
        if not self._undo_stack: return
        self._redo_stack.append((copy.deepcopy(self.project.placements), self.selected_id))
        pls, sel = self._undo_stack.pop()
        self.project.placements, self.selected_id = pls, sel
        self._sync_undo_btns(); self.mark_dirty(); self.refresh_all()
        self.statusBar().showMessage("Дію скасовано (Ctrl+Z)", 2000)

    def redo(self):
        if not self._redo_stack: return
        self._undo_stack.append((copy.deepcopy(self.project.placements), self.selected_id))
        pls, sel = self._redo_stack.pop()
        self.project.placements, self.selected_id = pls, sel
        self._sync_undo_btns(); self.mark_dirty(); self.refresh_all()
        self.statusBar().showMessage("Дію повернуто (Ctrl+Y)", 2000)

    def copy_selected(self):
        if self.selected_id and self.selected_id != GHOST:
            self.copy_placement(self.selected_id)

    def copy_placement(self, pid: str):
        p = self.placement_by_id(pid)
        if p:
            self._clipboard_pl = copy.deepcopy(p)
            self.statusBar().showMessage("Плашку скопійовано (Ctrl+V щоб вставити)", 2000)

    def paste_placement(self):
        if not self._clipboard_pl or not self.info: return
        self.push_undo()
        c = copy.deepcopy(self._clipboard_pl)
        c.id = new_id()
        c.start = round(self.cur_time(), 2)
        self.project.placements.append(c)
        self.selected_id = c.id
        self.mark_dirty(); self.refresh_all()
        self.statusBar().showMessage("Плашку вставлено", 2000)

    def clear_all_placements(self):
        if not self.project.placements: return
        self.push_undo()
        self.project.placements.clear()
        self.selected_id = None
        self.mark_dirty(); self.refresh_all()
        self.statusBar().showMessage("Усі плашки видалено (Ctrl+Z щоб повернути)", 2500)

    def profile_of(self, pid): return self.library.profiles.get(pid)

    def cur_profile(self): return self.profile_of(self.current_profile_id)

    def video_size(self): return (self.info.width, self.info.height) if self.info else (1080, 1920)

    def cur_time(self): return self.pause_ctx.start if self.pause_ctx else self.main_player.position() / 1000.0

    def duration(self): return self.info.duration if self.info else 0.0

    def placement_by_id(self, pid):
        if pid == GHOST: return self.ghost
        return next((p for p in self.project.placements if p.id == pid), None)

    def mark_dirty(self):
        self.dirty = True; self._sig = None; self.update_title()

    def update_title(self):
        n = os.path.basename(self.project_path) if self.project_path else "Новий проєкт"
        self.setWindowTitle(f"BANNER LAB — {n}{' *' if self.dirty else ''}")
        if hasattr(self, "lbl_projname"):
            self.lbl_projname.setText(n)
            import time as _t
            self.lbl_saved.setText("· не збережено" if self.dirty else
                                   (f"· збережено о {_t.strftime('%H:%M', _t.localtime(self._saved_at))}" if getattr(self, "_saved_at", 0) else ""))

    def snapshot(self):
        used = {p.profile_id for p in self.project.placements} | ({self.current_profile_id} if self.current_profile_id else set())
        self.project.profiles = {k: copy.deepcopy(self.library.profiles[k]) for k in used if k in self.library.profiles}

    def save_project(self, as_new=False):
        if as_new or not self.project_path:
            path, _ = QFileDialog.getSaveFileName(self, "Зберегти проєкт", "", "BANNER LAB (*.bsproj)")
            if not path: return
            if not path.endswith(".bsproj"): path += ".bsproj"
            self.project_path = path
        self.snapshot(); self.project.save(self.project_path); self.dirty = False
        import time as _t; self._saved_at = _t.time(); self.update_title()
        from core import autosave; autosave.clear()
        self._remember_recent(self.project_path)

    def open_project(self, path: str | None = None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Відкрити проєкт", "", "BANNER LAB (*.bsproj)")
        if not path: return
        try: pr = Project.load(path)
        except Exception as e: show_notice(self, "Проєкт", f"Не вдалося відкрити: {e}", "error"); return
        self.library.merge_missing(pr.profiles); self.project = pr; self.project_path = path
        self.selected_id = None; self.refresh_profiles()
        if pr.video_path and os.path.exists(pr.video_path): self.load_video(pr.video_path)
        else: show_notice(self, "Проєкт", f"Відео не знайдено:\n{pr.video_path}\nВідкрийте його через «＋ Відео».", "warn")
        self.dirty = False; self.refresh_all()
        self._remember_recent(path)

    def _remember_recent(self, path: str):
        from .start_panel import add_recent
        add_recent(self._ui_state, path); self._save_state()

    def _get_silence_points(self, path: str) -> list[float]:
        if path not in self._silence_cache:
            self._silence_cache[path] = find_speech_pauses(path)
        return self._silence_cache[path]

    def add_placement(self):
        p = self.cur_profile()
        if not p or not self.info:
            show_notice(self, "Додавання плашки", "Завантажте відео та виберіть профіль плашки.", "info"); return
        d = AutoFillDialog(self, p, self.info.duration, getattr(p, "auto_mode", self.mode_new))
        if not d.exec(): return
        self.library.save()
        if d.action in ("full", "single"): self.push_undo()
        if d.action == "full":
            if d.replace.isChecked():
                self.project.placements = [x for x in self.project.placements if x.profile_id != p.id]
            spts = self._get_silence_points(self.orig_video) if d.smart_pause.isChecked() else None
            rad = d.snap_rad.value() if d.smart_pause.isChecked() else 0.0
            cuts = None
            if getattr(d, "scene_cuts", None) is not None and d.scene_cuts.isChecked():
                rad = rad or 1.5
                if self.orig_video not in self._cuts_cache:
                    self.statusBar().showMessage("Шукаю склейки у відео…")
                    QApplication.processEvents()
                    from core.probe import find_scene_cuts
                    self._cuts_cache[self.orig_video] = find_scene_cuts(self.orig_video)
                cuts = self._cuts_cache[self.orig_video]
                self._ui_state["autofill_scene"] = True
            else:
                self._ui_state["autofill_scene"] = False
            pls = auto_fill_profile(p, self.info.duration, p.auto_mode, silence_points=spts, snap_radius=rad,
                                    scene_cuts=cuts)
            self.project.placements.extend(pls)
            self.selected_id = None
            # Якщо є пачка відео — також автоматично підлаштовуємо під довжину кожного відео в пачці!
            if len(self._video_queue) > 1:
                self._queue_placements[self.orig_video] = copy.deepcopy(self.project.placements)
            self.mark_dirty(); self.refresh_all()
            self.statusBar().showMessage(f"Додано {len(pls)} появ «{p.name}» на всю довжину відео", 4000)
        elif d.action == "single":
            t = round(self.cur_time(), 2)
            pl = Placement(profile_id=p.id, mode=p.auto_mode, start=t, duration=p.default_duration)
            self.project.placements.append(pl); self.selected_id = pl.id
            self.mark_dirty(); self.refresh_all()

    def delete_placement(self, pid):
        self.push_undo()
        self.project.placements = [p for p in self.project.placements if p.id != pid]
        if self.selected_id == pid: self.selected_id = None
        self._ghost_visible = False
        self.mark_dirty(); self.refresh_all()

    def delete_selected(self):
        if self.selected_id and self.selected_id != GHOST: self.delete_placement(self.selected_id)

    def duplicate_placement(self, pid):
        p = self.placement_by_id(pid)
        if not p: return
        self.push_undo()
        c = copy.deepcopy(p); c.id = new_id(); c.start = round(p.start + p.duration + 0.5, 2)
        self.project.placements.append(c); self.selected_id = c.id; self.mark_dirty(); self.refresh_all()

    def select_placement(self, pid):
        self.selected_id = pid
        p = self.placement_by_id(pid) if pid else None
        if p: self.current_profile_id = p.profile_id; self.refresh_profiles()
        self.refresh_all()

    def on_timeline_edit(self, pid): self.refresh_inspector(); self.mark_dirty()

