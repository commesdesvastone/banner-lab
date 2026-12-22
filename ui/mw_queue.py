"""Черга відео (пачка) і перетягування файлів.
(Частина MainWindow; методи працюють з тим самим self.)"""
import copy
import os
from pathlib import Path
from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (QListWidgetItem, QFileDialog)

from core import bgpool
from core.probe import find_speech_pauses, probe
from .common import VIDEO_EXTS, VIDEO_FILTER, BANNER_MIME, QUEUE_ICON


class QueueMixin:
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            vids = [u for u in e.mimeData().urls() if Path(u.toLocalFile()).suffix.lower() in VIDEO_EXTS]
            if vids:
                self.drop_overlay.start(len(vids))
                e.acceptProposedAction(); return

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dragLeaveEvent(self, e):
        self.drop_overlay.stop()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        self.drop_overlay.stop()
        self.handle_video_drop(e)

    # --- прев'ю: і файли відео, і картка плашки з бібліотеки (перетягування ЛКМ) ---
    def _drag_banner(self, e):
        """Профіль для перетягування картки плашки; None — це не плашка (або немає відео)."""
        md = e.mimeData()
        if not md.hasFormat(BANNER_MIME):
            return None
        prof = self.profile_of(bytes(md.data(BANNER_MIME).data()).decode("utf-8", "ignore"))
        if not prof or not self.info:
            return None
        return prof

    def on_view_drag(self, e):
        if e.mimeData().hasFormat(BANNER_MIME):
            hit = self._drag_banner(e)
            if hit is None:
                e.ignore(); return
            prof = hit
            cx, cy, sc = self.remembered_geometry(prof)      # плашка стане туди, де була востаннє
            W, H = self.video_size(); fw, fh = self.banner_box_frac(prof, sc)
            box = self.view.mapFromScene(QRectF((cx - fw / 2) * W, (cy - fh / 2) * H, fw * W, fh * H)).boundingRect()
            paths = self._video_queue if len(self._video_queue) > 1 else [self.orig_video]
            where = f" · {len(paths)} відео" if len(paths) > 1 else ""
            has = any(self.placements_of(v) for v in paths)
            self.drop_overlay.start_banner(QRectF(box), (f"Замінити на «{prof.name}»" if has else f"Додати «{prof.name}»") + where)
            e.setDropAction(Qt.DropAction.CopyAction); e.accept()
            return
        self.dragEnterEvent(e)

    def on_view_drop(self, e):
        if e.mimeData().hasFormat(BANNER_MIME):
            self.drop_overlay.stop()
            hit = self._drag_banner(e)
            if hit is None:
                return
            if self.add_placement_at(hit.id):
                e.setDropAction(Qt.DropAction.CopyAction); e.accept()
            return
        self.handle_video_drop(e)

    def handle_video_drop(self, e):
        if hasattr(self, 'drop_overlay'): self.drop_overlay.stop()
        files = [u.toLocalFile() for u in e.mimeData().urls() if Path(u.toLocalFile()).suffix.lower() in VIDEO_EXTS]
        if not files: return
        e.acceptProposedAction()
        if len(files) > 1:
            self.set_video_queue(files)
        else:
            self.open_single_video(files[0])

    def open_external(self, paths: list[str], bring_front: bool = True):
        """Шляхи з командного рядка (або від другого запуску програми): вікно — на передній план,
        .bsproj — відкрити проєкт, відео — як перетягування (одне — окремо, кілька — черга)."""
        if bring_front:
            if self.isMinimized(): self.showNormal()
            self.raise_(); self.activateWindow()
        projects = [p for p in paths if p.lower().endswith(".bsproj") and os.path.isfile(p)]
        files = [p for p in paths if Path(p).suffix.lower() in VIDEO_EXTS and os.path.isfile(p)]
        if projects:
            self.open_project(projects[0])
        elif len(files) > 1:
            self.set_video_queue(files)
        elif files:
            self.open_single_video(files[0])

    def open_video_batch(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Виберіть відео пачкою", "", VIDEO_FILTER)
        if not files: return
        self.set_video_queue(files)

    def _warm_media(self, paths):
        """Наперед, у фоні: відомості й паузи мовлення — тоді автозаповнення й експорт не чекають на FFmpeg."""
        for path in paths:
            def run(p=path):
                if p == self.orig_video or p in self._video_queue:     # відео вже прибрали — не витрачаємо час
                    probe(p); find_speech_pauses(p)
            bgpool.shared().submit(run, bgpool.WARM)

    def _open_first(self, order) -> bool:
        """Відкрити перше з відео черги (номери `order`), яке читається: файл може бути пошкоджений."""
        for i in order:
            path = self._video_queue[i]
            self._queue_idx = i
            if self.load_video(path, placements=self._queue_placements.get(path, [])) is not False:
                return True
        return False

    def set_video_queue(self, files: list[str]):
        self._analyze_first(files[:1], False)                # до зміни стану: поки читаємо, вікно живе
        self._video_queue = list(files)
        self._queue_placements.clear(); self._queue_cleared.clear(); self._histories.clear()
        self._queue_idx = 0 if files else -1
        self._refresh_queue_ui()
        if files:
            self._open_first(range(len(files)))
            self.auto_apply_banner(list(files))
            self._warm_media(files)
            self.proxies.prefetch([f for f in files if f != self.orig_video])          # важкі відео черги — легка копія для прев'ю заздалегідь

    def open_single_video(self, path: str):
        """Одне відео (кнопка «Відео» або перетягування одного файлу): черга скидається, плашки — з чистого
        аркуша (раніше лишались плашки попереднього відео й опинялись за межами нового ролика)."""
        if path == self.orig_video and not self._video_queue:
            return
        self._analyze_first([path], False)
        self._video_queue = []; self._queue_idx = -1
        self._queue_placements.clear(); self._queue_cleared.clear()
        self.load_video(path, placements=[])
        self._refresh_queue_ui()
        if self.orig_video == path:
            self.auto_apply_banner([path])

    def queue_context_menu(self, pos):
        it = self.queue_list.itemAt(pos)
        if it is None:
            return
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        row = self.queue_list.row(it)
        m.addAction("Відкрити це відео", lambda: self.step_queue(row - self._queue_idx)).setEnabled(
            len(self._video_queue) > 1 and row != self._queue_idx)
        m.addAction("Прибрати з черги  (Delete)", lambda: self.remove_from_queue(row))
        if len(self._video_queue) > 1:
            m.addSeparator()
            m.addAction(f"Прибрати всі відео з черги ({len(self._video_queue)})", self.remove_all_from_queue)
        m.exec(self.queue_list.viewport().mapToGlobal(pos))

    def remove_from_queue(self, row: int):
        """Прибрати відео з черги (× на рядку, меню, Delete у списку черги). Плашки його йдуть разом із ним;
        Ctrl+Z повертає відео на те саме місце з його плашками. Поточне відео → відкривається наступне;
        останнє → порожній стан, як на старті."""
        items = list(self._video_queue) if len(self._video_queue) > 1 else ([self.orig_video] if self.orig_video else [])
        if not 0 <= row < len(items):
            return
        path = items[row]
        self.stop_pause()
        self.push_undo(batch=True, queue=True)
        if len(items) == 1:
            self._close_current_video()
            self._video_queue = []; self._queue_idx = -1
            self._queue_placements.pop(path, None); self._queue_cleared.discard(path)
            self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()
        else:
            rest = items[:row] + items[row + 1:]
            self._queue_placements.pop(path, None); self._queue_cleared.discard(path)
            self._video_queue = rest
            if path == self.orig_video:
                ni = min(row, len(rest) - 1)
                if not self._open_first([*range(ni, len(rest)), *range(ni - 1, -1, -1)]):
                    self._video_queue = []; self._queue_idx = -1     # жодне з решти не читається
                    self._queue_placements.clear(); self._queue_cleared.clear()
                    self._close_current_video(); self.refresh_all()
            else:
                self._queue_idx = rest.index(self.orig_video)
                self._refresh_queue_ui()
            self.mark_dirty()
        self.statusBar().showMessage(f"«{os.path.basename(path)}» прибрано з черги. Ctrl+Z — повернути", 4000)

    def remove_all_from_queue(self):
        """Прибрати всі відео пачки одразу (кошик біля «Відео · N», меню черги) — порожній стан, як на старті.
        Без підтвердження: файли на диску не чіпаються, один Ctrl+Z повертає всю чергу з плашками."""
        if len(self._video_queue) < 2:
            self.remove_from_queue(0); return
        n = len(self._video_queue)
        self.stop_pause()
        self.push_undo(batch=True, queue=True)
        self._video_queue = []; self._queue_idx = -1
        self._queue_placements.clear(); self._queue_cleared.clear()
        self._close_current_video()
        self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()
        self.statusBar().showMessage(f"З черги прибрано всі відео ({n}). Ctrl+Z — повернути", 5000)

    def clear_queue(self):
        self._video_queue = []; self._queue_idx = -1; self._queue_placements.clear(); self._queue_cleared.clear()
        self._histories.clear()                       # лишається історія лише відкритого відео
        self._refresh_queue_ui()

    def step_queue(self, delta: int):
        if not self._video_queue: return
        ni = max(0, min(len(self._video_queue) - 1, self._queue_idx + delta))
        self._analyze_first([self._video_queue[ni]], False)
        if self.orig_video:
            self._queue_placements[self.orig_video] = copy.deepcopy(self.project.placements)
        if ni != self._queue_idx:
            was, self._queue_idx = self._queue_idx, ni
            self._refresh_queue_ui()
            path = self._video_queue[ni]
            # плашки саме цього відео; ще не відкрите відео — порожнє (експорт розставить «авто», див. черга)
            if self.load_video(path, placements=self._queue_placements.get(path, [])) is False:
                self._queue_idx = was                  # не відкрилось — лишаємось на попередньому відео
                self._refresh_queue_ui()

    def _refresh_queue_ui(self):
        has_q = len(self._video_queue) > 1
        items = list(self._video_queue) if has_q else ([self.orig_video] if self.orig_video else [])
        cur = self._queue_idx if has_q else 0
        self.queue_bar.setVisible(False)          # стара смуга черги замінена списком «Відео» зліва
        n = len(self._video_queue)
        self.btn_seg_videos.setText(f"Відео · {len(items)}" if items else "Відео")
        if getattr(self, "_left_collapsed", False): self.refresh_rail()
        self.lbl_queue_h.setText(f"ЧЕРГА ВІДЕО · {len(items)}")
        self.btn_export.setText("Експорт")
        self.btn_export.setToolTip(f"Експортувати {len(items)} відео в останню папку (Ctrl+E)" if items else "")
        prev_n = getattr(self, "_queue_seen", 0)
        if has_q and n > prev_n:
            self.show_left_page(1)                 # кинули пачку — видно список відео
        self._queue_seen = n
        self.queue_list.blockSignals(True); self.queue_list.clear()
        for i, path in enumerate(items):
            pls = self.project.placements if i == cur else self._queue_placements.get(path)
            # «авто» — лише якщо експорт справді сам розставить плашки (не очищене відео і є профіль)
            # (окреме відео експорт не заповнює сам — там «авто» не буває)
            auto = has_q and path not in self._queue_cleared and bool(self.cur_profile() or self.project.placements)
            reason = getattr(self, "_queue_skip_reason", {}).get(path)
            sub = f"{len(pls)} плашок" if pls else (reason or ("авто" if auto else "без плашок"))
            ico = self._thumb_icon(("vid", path), path, None, size=QUEUE_ICON, checker=False)
            if ("vid", path) in self._thumb_pending:
                sub += " · завантаження…"
            it = QListWidgetItem(ico, f"{os.path.basename(path)}\n{sub}")
            it.setToolTip(path); self.queue_list.addItem(it)
        if items:
            self.queue_list.setCurrentRow(cur)
        self.queue_list.blockSignals(False)
        self._sync_queue_clear_btn()
        self.act_clear_all.setVisible(has_q)
        self.act_clear_all.setText(f"Видалити на всіх відео ({n})")
        self.btn_q_prev.setEnabled(has_q and self._queue_idx > 0)
        self.btn_q_next.setEnabled(has_q and self._queue_idx < n - 1)
        self._adapt_header()

    def _update_queue_icon(self, path: str):
        """Мініатюра одного відео готова: оновити лише його рядок, а не перебудовувати всю чергу."""
        for i in range(self.queue_list.count()):
            it = self.queue_list.item(i)
            if it.toolTip() == path:
                it.setIcon(self._thumb_icon(("vid", path), path, None, size=QUEUE_ICON, checker=False))
                it.setText(it.text().replace(" · завантаження…", ""))

    def add_videos_to_queue(self):
        """«+» у черзі: додати відео до вже відкритих, не втрачаючи розставлених плашок."""
        files, _ = QFileDialog.getOpenFileNames(self, "Додати відео в чергу", "", VIDEO_FILTER)
        if not files: return
        if not self.orig_video and not self._video_queue:
            self.set_video_queue(files); return
        base = list(self._video_queue) if len(self._video_queue) > 1 else [self.orig_video]
        if self.orig_video:
            self._queue_placements[self.orig_video] = copy.deepcopy(self.project.placements)
        known = {os.path.normcase(p) for p in base}
        fresh = [f for f in files if os.path.normcase(f) not in known]
        base += fresh
        self._video_queue = base
        self._queue_idx = base.index(self.orig_video) if self.orig_video in base else 0
        self._refresh_queue_ui()
        self.statusBar().showMessage(f"У черзі {len(base)} відео", 3000)
        self.auto_apply_banner(fresh)
        self._warm_media(fresh)
        self.proxies.prefetch(fresh)
