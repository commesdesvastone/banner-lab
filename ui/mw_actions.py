"""Дії: експорт (одне відео / пачка) і оновлення програми.
(Частина MainWindow; методи працюють з тим самим self.)"""
import copy
import os
import threading
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QFileDialog,
                               QMessageBox, QApplication)

from core.store import save_ui_state
from .dialogs import UpdateDialog, show_notice, ask_confirm
from .dialogs import report as _report
from core.applog import get_logger

_log = get_logger(__name__)
from core.updater import APP_VERSION, DEFAULT_REPO, check_github_release
from .icons import ico_update
from .common import VIDEO_FILTER


class ActionsMixin:
    def check_updates_silent(self):
        repo = self._ui_state.get("github_repo", DEFAULT_REPO)
        def run():
            res = check_github_release(repo, APP_VERSION, timeout=6.0)
            self._upd_sig.done.emit(res)
        threading.Thread(target=run, daemon=True).start()

    def _on_silent_update(self, res: dict):
        self._last_update_res = res
        has_upd = bool(res.get("ok") and res.get("has_update"))
        self.btn_update.setEnabled(has_upd)
        self.btn_update.setVisible(has_upd)          # кнопка з'являється лише коли є нова версія
        if has_upd:
            lat = res.get("latest_version", "")
            self._upd_text = f"Оновити ({lat})"; self.btn_update.setText(self._upd_text)
            self.btn_update.setIcon(ico_update("#ff5c85"))
            self.btn_update.setObjectName("accent_soft")
            self.btn_update.setToolTip(f"Доступна нова версія {lat}! Натисніть для оновлення.")
        else:
            self._upd_text = "Оновити"; self.btn_update.setText(self._upd_text)
            self.btn_update.setIcon(ico_update("#544f63"))
            self.btn_update.setObjectName("ghost")
            self.btn_update.setToolTip(f"Оновлень немає (v{APP_VERSION}). Налаштування: ☰ → Налаштування…")
        self.btn_update.style().unpolish(self.btn_update)
        self.btn_update.style().polish(self.btn_update)
        self._adapt_header()

    def save_error_report(self):
        """Меню → «Зберегти звіт про помилку…»: zip із журналами, який користувач надсилає розробнику."""
        path = _report.save_report(self)
        if path:
            self.statusBar().showMessage(f"Звіт збережено: {path}", 8000)

    def open_log_folder(self):
        _report.open_log_folder()

    def open_updater(self):
        try:
            self._open_updater()
        except Exception as e:
            import traceback
            _log.exception("Не вдалося відкрити вікно оновлення")
            QMessageBox.critical(self, "Оновлення", f"Не вдалося відкрити вікно оновлення:\n{e}\n\n{traceback.format_exc()[-800:]}")

    def _open_updater(self):
        app_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        repo = self._ui_state.get("github_repo", DEFAULT_REPO)
        dlg = UpdateDialog(self, repo, app_root, initial_result=self._last_update_res)
        def save_repo(slug):
            self._ui_state["github_repo"] = slug
            save_ui_state(self._ui_state)
        dlg.on_repo_changed = save_repo
        dlg.on_update_ready = lambda: QApplication.quit()
        dlg.exec()
        if dlg._result and dlg._result.get("ok"):
            self._on_silent_update(dlg._result)

    # --- експорт в один клік (кнопка «Експорт», Ctrl+E); ▾ — діалог експорту як раніше ---
    def export_files_and_map(self):
        """(відео, {відео: появи}, профілі автозаповнення, очищені відео) — для пачки або одного відео."""
        files = list(self._video_queue) if len(self._video_queue) > 1 else ([self.orig_video] if self.orig_video else [])
        qmap = copy.deepcopy(self._queue_placements)
        if self.orig_video:
            qmap[self.orig_video] = copy.deepcopy(self.project.placements)
        profs = dict(self.library.profiles)
        prof = self.cur_profile()
        used = [profs[pid] for pid in dict.fromkeys(p.profile_id for p in self.project.placements) if pid in profs] or ([prof] if prof and len(files) > 1 else [])          # одне відео експорт сам не заповнює
        keep_empty = self.cleared_videos(files) if len(files) > 1 else set(files)
        return files, qmap, used, keep_empty

    def export_quick(self):
        qe = self._quick_export
        if qe.running():
            if ask_confirm(self, "Експорт", "Зупинити експорт? Готові відео залишаться в папці."):
                qe.cancel()
            return
        files, qmap, used, keep_empty = self.export_files_and_map()
        if not files:
            show_notice(self, "Експорт", "Перетягніть відео у вікно — плашка стане сама, далі «Експорт».", "info"); return
        if getattr(self, "_auto_banner_busy", False):
            self.statusBar().showMessage("Зачекайте: плашка ще розставляється на відео…", 3000); return
        folder = qe.resolve_folder(self._settings, self._ui_state)
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, "Куди зберігати готові відео", self._ui_state.get("export_folder", ""))
            if not folder:
                return
        empty = qe.empty_files(files, qmap, used, keep_empty)
        if empty and self._settings.get("warn_no_banner", True):
            from .dialogs import confirm_no_banner_export
            if not confirm_no_banner_export(self, [os.path.basename(f) for f in empty]):
                return
        self._ui_state["export_folder"] = folder; self._save_state()
        self.stop_pause(); self.main_player.pause()
        qe.start(files, dict(self.library.profiles), qmap, used, keep_empty, folder, self._ui_state, self.export_workers())

    def export_workers(self) -> int:
        from core.batch import default_workers
        return default_workers()                  # Налаштування → Експорт → «Паралельно» (0 — авто)

    def _on_quick_progress(self, text: str, frac: float):
        self.btn_export.set_progress(text, frac)
        if not hasattr(self, "_qe_tb"):
            from .winnative import TaskbarProgress
            self._qe_tb = TaskbarProgress(self)
        self._qe_tb.set(frac)

    def _on_quick_done(self, ok: int, total: int, folder: str, err: str):
        self.btn_export.set_progress(None, 0.0)
        if hasattr(self, "_qe_tb"):
            self._qe_tb.clear()
        if err == "скасовано":
            self.statusBar().showMessage(f"Експорт скасовано: готово {ok} з {total}", 6000)
        elif err:
            _log.warning("Експорт: %s", err)
            self.statusBar().showMessage(f"Готово {ok} з {total} відео · помилки: {err[:160]}", 12000)
        else:
            self.statusBar().showMessage(f"Готово: {ok} відео", 15000)
            from .dialogs import play_done_chime
            play_done_chime()
            if self._ui_state.get("export_notify", True) and not self.isActiveWindow():
                from .winnative import notify, flash_if_inactive
                notify(self, "BANNER LAB — експорт", f"Готово: {ok} відео")
                flash_if_inactive(self)
        self._last_export_folder = folder
        self.btn_open_out.setVisible(bool(ok and folder))
        if ok and folder:
            QTimer.singleShot(15000, lambda: self.btn_open_out.setVisible(False))

    def open_export_folder(self):
        f = getattr(self, "_last_export_folder", "")
        if f and os.path.isdir(f):
            os.startfile(f)  # noqa  (Windows)
        self.btn_open_out.setVisible(False)

    def export_video(self):
        """▾ біля «Експорт» — діалог експорту з усіма параметрами (як раніше)."""
        if self._quick_export.running():
            self.statusBar().showMessage("Іде експорт — дочекайтеся або зупиніть його кнопкою «Експорт»", 4000); return
        if len(self._video_queue) > 1:
            msg = QMessageBox(self)
            msg.setWindowTitle("Експорт")
            msg.setText(f"У черзі завантажено {len(self._video_queue)} відео.\nЯк експортувати?")
            b_all = msg.addButton(f"Усю пачку ({len(self._video_queue)} відео)", QMessageBox.ButtonRole.AcceptRole)
            b_one = msg.addButton("Лише поточне відео", QMessageBox.ButtonRole.ActionRole)
            msg.addButton("Скасувати", QMessageBox.ButtonRole.RejectRole)
            msg.exec()
            if msg.clickedButton() == b_all:
                self.batch_export(); return
            elif msg.clickedButton() != b_one:
                return

        if not self.info:
            show_notice(self, "Експорт", "Завантажте відео та додайте плашку (кнопка «➜ Додати» біля профілю).", "info"); return
        default = str(Path(self.project.video_path).with_name(Path(self.project.video_path).stem + "_banners.mp4"))
        folder = self._settings.get("export_folder", "")          # Налаштування → Експорт → Папка за замовчуванням
        if folder and os.path.isdir(folder):
            default = os.path.join(folder, Path(default).name)
        out, _ = QFileDialog.getSaveFileName(self, "Зберегти готове відео", default, "MP4 (*.mp4)")
        if not out: return
        if not out.lower().endswith(".mp4"): out += ".mp4"
        self.stop_pause(); self.main_player.pause()
        # без плашок — дозволено; після кнопки «Експорт» діалог попередить
        self._open_export_dialog([self.project.video_path],
                                 {self.project.video_path: copy.deepcopy(self.project.placements)}, [], single_out=out,
                                 keep_empty={self.project.video_path})

    def _open_export_dialog(self, files, saved_map, used_profs, single_out=None, keep_empty=None):
        from .export_dialog import ExportDialog
        warnings = []
        if self.info and self.project.placements:
            try:
                from core.checks import check_project
                warnings = check_project(self.project, self.library.profiles, self.info)
            except Exception:
                warnings = []
        dlg = ExportDialog(self, files, dict(self.library.profiles), saved_map, used_profs, single_out=single_out,
                           ui_state=self._ui_state, warnings=warnings, keep_empty=keep_empty,
                           settings=self._settings)
        dlg.exec()
        self._save_state()

    def batch_export(self):
        prof = self.cur_profile()
        if not self.project.placements and not prof:
            show_notice(self, "Експорт пачки", "Виберіть профіль банера або додайте появи.", "info"); return
        files = list(self._video_queue) if len(self._video_queue) > 1 else []
        if not files:
            files, _ = QFileDialog.getOpenFileNames(self, "Відеоролики для пакетної обробки", "", VIDEO_FILTER)
        if not files: return
        if self.orig_video:
            self._queue_placements[self.orig_video] = copy.deepcopy(self.project.placements)
        self.stop_pause(); self.main_player.pause()
        profs = dict(self.library.profiles)
        used_profs = [profs[pid] for pid in dict.fromkeys(p.profile_id for p in self.project.placements) if pid in profs] or ([prof] if prof else [])
        self._open_export_dialog(files, copy.deepcopy(self._queue_placements), used_profs,
                                 keep_empty=self.cleared_videos(files))
