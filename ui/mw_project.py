"""Проєкт і появи плашок: undo/redo, копіювання, додавання, збереження.
(Частина MainWindow; методи працюють з тим самим self.)"""
import copy
import os
import threading
import time
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QFileDialog

from core.models import PAUSE, Project, new_id, placement_from_profile, remember_use
from core.probe import find_speech_pauses, probe
from core.batch import fill_profile_on_video, is_analyzed, prefetch
from core.timing import clamp_duration, cut_by_end, overlaps, pause_video_min, place_manual, place_pause_free, tail_guard
from .dialogs import AutoFillDialog, show_notice, ask_confirm
from .common import GHOST
from core.applog import get_logger

_log = get_logger(__name__)


class _AnalysisSignals(QObject):
    progress = Signal(int, int)
    done = Signal()


class ProjectMixin:
    # Історія Ctrl+Z / Ctrl+Y — окрема для кожного відео пачки: _undo_stack/_redo_stack — історія відкритого відео,
    # _histories — історії інших відео (у пам'яті, поки пачка відкрита).
    # Запис: (плашки поточного відео, вибрана, знімок пачки або None). Знімок пачки ({відео: плашки}, очищені) —
    # лише для масового видалення на всіх відео: той самий запис лежить в історії КОЖНОГО відео пачки,
    # тож один Ctrl+Z з будь-якого відео повертає все, а з історій інших відео запис зникає.
    def push_undo(self, batch: bool = False, queue: bool = False):
        """batch — запис для всієї пачки (у кожній історії); queue — ще й склад черги та відкрите відео
        (прибирання відео з черги)."""
        entry = (copy.deepcopy(self.project.placements), self.selected_id,
                 self._queue_snapshot(queue) if batch else None)
        self._edit_key = None
        self._undo_stack.append(entry)
        if len(self._undo_stack) > 50: self._undo_stack.pop(0)
        self._redo_stack.clear()
        if batch:
            for path in self._video_queue:
                if path != self.orig_video:
                    u, r = self._histories.setdefault(path, ([], []))
                    u.append(entry); r.clear()
        self._sync_undo_btns()

    # Жест мишею (клік / перетягування плашки): знімок робимо на натисканні, а якщо нічого не змінилось —
    # прибираємо. Раніше кожен клік по плашці лишав порожній крок Ctrl+Z і стирав Ctrl+Y.
    def begin_gesture(self):
        redo = list(self._redo_stack)
        self.push_undo()
        self._gesture = (self._undo_stack[-1], redo)

    def finish_gesture(self):
        g, self._gesture = getattr(self, "_gesture", None), None
        if (g and self._undo_stack and self._undo_stack[-1] is g[0]
                and [p.to_dict() for p in g[0][0]] == [p.to_dict() for p in self.project.placements]):
            self._undo_stack.pop(); self._redo_stack[:] = g[1]
            self._sync_undo_btns(); self._sig = None; self._remember_selected()
            return
        self.mark_dirty()

    def edit_undo(self, key):
        """Крок Ctrl+Z для полів інспектора: серія змін одного поля (слайдер, набір числа) — один крок."""
        now, k = time.monotonic(), (self.selected_id, key)
        if getattr(self, "_edit_key", None) != k or now - self._edit_t > 1.0:
            self.push_undo()
        self._edit_key, self._edit_t = k, now

    def _rebind_pause(self):
        """Поява, на паузі якої стоїть прев'ю, змінилась: після Ctrl+Z — новий об'єкт із тим самим id, після
        видалення чи заміни — її немає (відео йде далі або далі стоїть, якщо стояло)."""
        if not self.pause_ctx:
            return
        p = self.placement_by_id(self.pause_ctx.id)
        if p is not None and p.mode == PAUSE:
            self.pause_ctx = p
        elif self._pause_running:
            self.pause_timer.stop(); self.end_pause()
        else:
            self.stop_pause()

    def has_work(self) -> bool:
        """Чи є що втрачати: плашки (на будь-якому відео черги) або відкритий файл проєкту."""
        return bool(self.project.placements or self.project_path or any(self._queue_placements.values()))

    def _switch_history(self, old: str, new: str):
        """Інше відео відкрито — Ctrl+Z / Ctrl+Y працюють з його власною історією."""
        if old == new:
            return
        if old:
            self._histories[old] = (self._undo_stack, self._redo_stack)
        self._undo_stack, self._redo_stack = self._histories.pop(new, ([], [])) if new else ([], [])
        self._sync_undo_btns()

    def _queue_snapshot(self, queue: bool = False) -> tuple:
        """({відео: плашки} для всієї пачки, включно з поточним відео; множина очищених відео)
        і, якщо queue, — (склад черги, відкрите відео): щоб Ctrl+Z повернув прибране з черги відео."""
        snap = copy.deepcopy(self._queue_placements)
        if self.orig_video:
            snap[self.orig_video] = copy.deepcopy(self.project.placements)
        if queue:
            return snap, set(self._queue_cleared), list(self._video_queue), self.orig_video
        return snap, set(self._queue_cleared)

    def _restore_step(self, entry, other_stack: list, undo: bool):
        pls, sel, snap = entry
        self._edit_key = None
        back = (copy.deepcopy(self.project.placements), self.selected_id,
                self._queue_snapshot(len(snap) > 2) if snap is not None else None)
        other_stack.append(back)
        if snap is not None:
            # масовий запис: прибрати його з історій інших відео, а зворотний — покласти їм теж
            for u, r in self._histories.values():
                src, dst = (u, r) if undo else (r, u)
                if any(x is entry for x in src):
                    src[:] = [x for x in src if x is not entry]; dst.append(back)
            qmap, cleared = snap[0], snap[1]
            self._queue_placements = copy.deepcopy(qmap); self._queue_cleared = set(cleared)
            if len(snap) > 2:                      # склад черги й відкрите відео (прибирання з черги)
                self._restore_queue(snap[2], snap[3], qmap, sel)
                return
            pls = copy.deepcopy(qmap.get(self.orig_video, pls))
        self.project.placements, self.selected_id = pls, sel
        self._rebind_pause()
        self._sync_undo_btns(); self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()

    def _restore_queue(self, queue: list, cur: str, qmap: dict, sel):
        self._video_queue = list(queue)
        if cur and cur != self.orig_video:
            if not self.orig_video:
                # редактор порожній (прибрали останнє відео): поточна історія і є історією цього відео
                self._histories[cur] = (self._undo_stack, self._redo_stack)
            self.load_video(cur, placements=qmap.get(cur, []))
        elif not cur and self.orig_video:
            self._close_current_video()            # історія лишається поточною: Ctrl+Z знову поверне відео
        else:
            self.project.placements = copy.deepcopy(qmap.get(cur, []))
        self._queue_idx = self._video_queue.index(cur) if cur in self._video_queue else -1
        self.selected_id = sel
        self._sync_undo_btns(); self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()

    def _sync_undo_btns(self):
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(bool(self._undo_stack))
            self.btn_redo.setEnabled(bool(self._redo_stack))

    def undo(self):
        if not self._undo_stack: return
        self._restore_step(self._undo_stack.pop(), self._redo_stack, undo=True)
        self.statusBar().showMessage("Дію скасовано (Ctrl+Z)", 2000)

    def redo(self):
        if not self._redo_stack: return
        self._restore_step(self._redo_stack.pop(), self._undo_stack, undo=False)
        self.statusBar().showMessage("Дію повернуто (Ctrl+Y)", 2000)

    def copy_selected(self):
        pls = [p for p in self.selected_placements() if p.id != GHOST]
        if len(pls) > 1:
            self._clipboard_pls = copy.deepcopy(sorted(pls, key=lambda x: x.start))
            self._clipboard_pl = copy.deepcopy(self._clipboard_pls[0])
            self.statusBar().showMessage(f"Скопійовано {len(pls)} плашок (Ctrl+V — вставити від позначки часу)", 2500)
        elif pls:
            self.copy_placement(pls[0].id)

    def copy_placement(self, pid: str):
        p = self.placement_by_id(pid)
        if p:
            self._clipboard_pl = copy.deepcopy(p); self._clipboard_pls = [copy.deepcopy(p)]
            self.statusBar().showMessage("Плашку скопійовано (Ctrl+V щоб вставити)", 2000)

    def paste_placement(self):
        """Ctrl+V: вставити скопійоване від позначки часу (кілька — зі збереженням проміжків між ними)."""
        src = getattr(self, "_clipboard_pls", None) or ([self._clipboard_pl] if self._clipboard_pl else [])
        if not src or not self.info: return
        t0, base = round(self.cur_time(), 2), min(p.start for p in src)
        new = []
        for p in src:
            c = copy.deepcopy(p); c.id = new_id()
            placed = self._place_manual(round(t0 + p.start - base, 2), c.duration, c.mode,
                                        extra=[(x.start, x.duration) for x in new if x.mode == PAUSE])
            if placed is not None:
                c.start, c.duration = placed; new.append(c)
        if not new:
            return
        self.push_undo()
        self.project.placements.extend(new)
        self.set_selection([c.id for c in new])
        self.mark_dirty(); self.refresh_all()
        skipped = len(src) - len(new)
        self.statusBar().showMessage(f"Вставлено {len(new)} плашок" + (f", {skipped} не вмістились" if skipped else "")
                                     if len(src) > 1 else "Плашку вставлено", 2500)

    def select_many(self, ids, primary=None):
        """Мультивибір з таймлайна (Ctrl/Shift+клік, рамка)."""
        self.set_selection(ids, primary)
        p = self.placement_by_id(self.selected_id) if self.selected_id else None
        if p and self.current_profile_id != p.profile_id:
            self.current_profile_id = p.profile_id; self.refresh_profiles()
        self.refresh_all()
        n = len(self.selected_ids)
        if n > 1:
            self.statusBar().showMessage(f"Вибрано {n} плашок: тягніть будь-яку — рухаються всі разом", 3000)

    def select_all_placements(self):
        """Ctrl+A / «Вибрати всі»: усі плашки поточного відео."""
        if getattr(self, "queue_list", None) is not None and self.queue_list.hasFocus():
            return
        ids = [p.id for p in sorted(self.project.placements, key=lambda x: x.start)]
        if ids:
            self.select_many(ids, ids[0])

    def clear_all_placements(self):
        """Лише поточне відео (таймлайн, меню, менша кнопка в пачці)."""
        n = len(self.project.placements)
        if not n: return
        self.push_undo()
        self.project.placements.clear(); self._rebind_pause()
        if self.orig_video: self._queue_cleared.add(self.orig_video)
        self.selected_id = None
        self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()
        self.statusBar().showMessage(f"Видалено {n} плашок на цьому відео. Ctrl+Z — відновити", 4000)

    def cleared_videos(self, files) -> set:
        """Відео, з яких користувач видалив плашки і які досі порожні: експорт без плашок (без автозаповнення)."""
        def pls_of(f):
            return self.project.placements if f == self.orig_video else self._queue_placements.get(f)
        return {f for f in files if f in self._queue_cleared and not pls_of(f)}

    def clear_placements_all_videos(self, confirm: bool = True):
        snap, _ = self._queue_snapshot()
        counts = {k: len(v) for k, v in snap.items() if v and k in self._video_queue}
        n, m = sum(counts.values()), len(counts)
        if not n:
            self._queue_cleared.update(self._video_queue); self._refresh_queue_ui()
            self.statusBar().showMessage("На відео пачки немає плашок — експортуються без плашок", 3000); return
        if confirm and not ask_confirm(self, "Видалити плашки",
                                       f"Видалити плашки на всіх {len(self._video_queue)} відео?\n"
                                       f"Це {n} плашок. Ctrl+Z — відновити."):
            return
        self.push_undo(batch=True)
        for path in self._video_queue:
            if path in self._queue_placements:
                self._queue_placements[path] = []
        self._queue_cleared.update(self._video_queue)        # експорт: без плашок, без автозаповнення
        self.project.placements = []; self.selected_id = None; self._rebind_pause()
        self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()
        self.statusBar().showMessage(f"Видалено {n} плашок на {m} відео. Ctrl+Z — відновити", 5000)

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
        if self.project.placements and self.orig_video in self._queue_cleared:
            self._queue_cleared.discard(self.orig_video)       # плашку додали знову — звичайне відео
        self._remember_selected()

    def _remember_selected(self):
        """Профіль запам'ятовує налаштування вибраної появи (позиція, розмір, ефекти, режим, тривалість) —
        з ними з'являться наступні появи цього профілю."""
        pl = self.placement_by_id(self.selected_id) if self.selected_id and self.selected_id != GHOST else None
        prof = self.profile_of(pl.profile_id) if pl else None
        if not prof:
            return
        old_label = (prof.auto_mode, prof.default_duration)
        cut = bool(self.info) and cut_by_end(pl.start, pl.duration, pl.mode, self.info.duration)
        if remember_use(prof, pl, cut):
            self.save_library_soon()
            if old_label != (prof.auto_mode, prof.default_duration) and hasattr(self, "profile_list"):
                self.refresh_profiles()          # підпис картки: «Pause · 4 с»

    def update_title(self):
        n = os.path.basename(self.project_path) if self.project_path else "Новий проєкт"
        self.setWindowTitle(f"BANNER LAB — {n}{' *' if self.dirty else ''}")
        if hasattr(self, "lbl_head"):
            self._adapt_header()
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
        else:
            path = self.project_path
        self.snapshot()
        try:
            self.project.save(path)
        except OSError as e:
            show_notice(self, "Проєкт", f"Не вдалося зберегти: {e}\nСпробуйте іншу папку: ☰ → «Зберегти як…»", "error")
            return
        self.project_path = path; self.dirty = False
        import time as _t; self._saved_at = _t.time(); self.update_title()
        from core import autosave; autosave.clear()
        self._remember_recent(self.project_path)

    def open_project(self, path: str | None = None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Відкрити проєкт", "", "BANNER LAB (*.bsproj)")
        if not path: return
        if self.dirty and self.has_work() and not ask_confirm(
                self, "Відкрити проєкт", "Є незбережені зміни. Відкрити інший проєкт без збереження?"):
            return
        try: pr = Project.load(path)
        except Exception as e: show_notice(self, "Проєкт", f"Не вдалося відкрити: {e}", "error"); return
        # проєкт відкривається на чистому місці: без черги, відео, історії Ctrl+Z та автоплашки попередньої роботи
        self._auto_token = getattr(self, "_auto_token", 0) + 1; self._auto_banner_busy = False
        if self.orig_video: self._close_current_video()
        self._video_queue = []; self._queue_idx = -1; self._queue_placements.clear(); self._queue_cleared.clear()
        self.library.merge_missing(pr.profiles); self.project = pr; self.project_path = path
        self.selected_id = None; self.refresh_profiles()
        if pr.video_path and os.path.exists(pr.video_path): self.load_video(pr.video_path)
        else: show_notice(self, "Проєкт", f"Відео не знайдено:\n{pr.video_path}\nВідкрийте його через «＋ Відео».", "warn")
        self._undo_stack, self._redo_stack = [], []; self._histories.clear(); self._sync_undo_btns()
        self._refresh_queue_ui()
        n_clamped = self.clamp_placements_to_clips()     # старі проєкти: поява не довша за кліп плашки
        self.dirty = bool(n_clamped); self.refresh_all()
        if n_clamped:
            self.statusBar().showMessage(f"Тривалість {n_clamped} появ скорочено до довжини кліпу плашки", 6000)
        self._remember_recent(path)

    def _remember_recent(self, path: str):
        from .start_panel import add_recent
        add_recent(self._ui_state, path); self._save_state()

    def _analyze_first(self, paths: list, silence: bool):
        """Прочитати відео й паузи мовлення у фонових потоках; вікно перемальовується і показує прогрес
        (раніше це йшло по одному в GUI-потоці: 16 відео — 14 с «Не відповідає»)."""
        todo = [p for p in paths if not is_analyzed(p, silence)]
        if not todo:
            return
        from PySide6.QtCore import QEventLoop
        loop = QEventLoop()
        sig = _AnalysisSignals()
        sig.progress.connect(lambda n, m: self.statusBar().showMessage(f"Аналізую відео: {n} / {m}…"))
        sig.done.connect(loop.quit)

        def run():
            try:
                prefetch(todo, todo if silence else (), on_done=sig.progress.emit)
            finally:
                sig.done.emit()
        threading.Thread(target=run, name="analyze", daemon=True).start()
        self.statusBar().showMessage("Читаю відео…")
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if self.statusBar().currentMessage().startswith(("Читаю відео", "Аналізую відео")):
            self.statusBar().clearMessage()

    def add_placement(self):
        p = self.cur_profile()
        if not p or not self.info:
            show_notice(self, "Додавання плашки", "Завантажте відео та виберіть профіль плашки.", "info"); return
        d = AutoFillDialog(self, p, self.info.duration, getattr(p, "auto_mode", self.mode_new),
                           busy=self._kept_pauses(p, self.orig_video))
        if not d.exec(): return
        self.library.save()
        if d.action == "full":
            self.fill_profile_full(p)
        elif d.action == "single":
            t = round(self.cur_time(), 2)
            dur = clamp_duration(p.default_duration, self._banner_max_dur(p))
            placed = self._place_manual(t, dur, p.auto_mode)
            if placed is None:
                return
            self.push_undo()
            pl = placement_from_profile(p, placed[0], placed[1])
            self.project.placements.append(pl); self.selected_id = pl.id
            self.mark_dirty(); self.refresh_all()

    def fill_profile_full(self, p, replace_all: bool = False) -> int:
        """«На всю довжину відео» з налаштуваннями діалогу «Додати на відео», збереженими в профілі
        (режим, тривалість, перша поява, крок, розумна пауза ± с, заміна попередніх появ).
        Один код і для кнопки діалогу, і для перетягування / подвійного кліку по картці. Один крок Ctrl+Z.
        У пачці — на ВСІ відео черги, кожне за власною довжиною й паузами мовлення (core.batch.fill_profile_on_video).
        replace_all (перетягування, подвійний клік) — нова плашка стає ЗАМІСТЬ усіх плашок відео, а не лише
        попередніх появ цього профілю. Відео, де нова не вміщується, лишається зі своїми плашками.
        Повертає кількість доданих появ."""
        if not self.info:
            return 0
        batch = len(self._video_queue) > 1
        paths = list(self._video_queue) if batch else [self.orig_video]
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt as _Qt
        if batch:
            self.statusBar().showMessage(f"Розставляю «{p.name}» на {len(paths)} відео…")
            QApplication.setOverrideCursor(_Qt.CursorShape.WaitCursor)
        try:
            self._analyze_first(paths, bool(p.auto_smart_pause))
            computed = {path: self.compute_fill(p, path, self.info.duration if path == self.orig_video else None,
                                                find_speech_pauses,
                                                self._kept_pauses(p, path, replace_all)) for path in paths}
        finally:
            if batch:
                QApplication.restoreOverrideCursor()
        new_map, added = self._merge_fill(p, computed, replace_all)
        if not added:
            self.statusBar().showMessage(f"Плашку «{p.name}» не додано: на відео немає місця з такими таймінгами "
                                         f"(після Pause відео має йти щонайменше {pause_video_min():g} с — "
                                         "і до Pause інших плашок)", 8000)
            return 0
        undo = ". Попередні плашки замінено, Ctrl+Z — повернути" \
            if replace_all and any(self.placements_of(path) for path in new_map) else ""
        if replace_all and getattr(self, "_auto_banner_busy", False):
            # автоплашка ще рахується у фоні: вибрано іншу — стара вже не має з'явитись
            self._auto_token += 1; self._auto_banner_busy = False
        self._apply_fill(p, new_map, batch)
        if batch:
            skipped = len(paths) - len(new_map)
            self.statusBar().showMessage(
                f"Додано {added} появ «{p.name}» на {len(new_map)} відео — кожне за своєю довжиною"
                + (f"; на {skipped} відео немає місця" if skipped else "") + undo, 6000)
        else:
            self.statusBar().showMessage(f"Додано {added} появ «{p.name}» на всю довжину відео" + undo, 4000)
        return added

    @staticmethod
    def compute_fill(p, path: str, duration: float | None, silence, busy=None) -> list | None:
        """Появи профілю p на одному відео (без Qt і без стану вікна — можна у фоновому потоці).
        None — не вдалося (файл не читається)."""
        try:
            return fill_profile_on_video(p, path, duration, silence=silence, busy=busy)
        except Exception:
            _log.warning("Не вдалося розставити плашку на %s", path, exc_info=True)
            return None

    def placements_of(self, path: str) -> list:
        return self.project.placements if path == self.orig_video else self._queue_placements.get(path, [])

    def _kept_pauses(self, p, path: str, replace_all: bool = False) -> list:
        """(start, duration) Pause, що лишаться на відео після автозаповнення профілем p (час джерела)."""
        if replace_all:
            return []
        return [(x.start, x.duration) for x in self.placements_of(path)
                if x.mode == PAUSE and not (p.auto_replace and x.profile_id == p.id)]

    def _merge_fill(self, p, computed: dict, replace_all: bool = False) -> tuple[dict, int]:
        """{відео: нові появи} → {відео: усі появи після додавання}, кількість доданих.
        Заміна попередніх появ профілю (auto_replace) або всіх плашок (replace_all); нові Pause не накладаються
        на Pause, що лишаються."""
        new_map: dict = {}
        added = 0
        skip = getattr(self, "_queue_skip_reason", None)     # шлях -> чому плашку не поставлено (рядок черги)
        if skip is None:
            skip = self._queue_skip_reason = {}
        for path, got in computed.items():
            if not got:
                if got is not None and not (p.auto_mode == PAUSE and self._kept_pauses(p, path, replace_all)):
                    skip[path] = "закоротке для Pause" if p.auto_mode == PAUSE else "немає місця для Overlay"
                continue
            skip.pop(path, None)
            base = self.placements_of(path)
            if replace_all:
                base = []
            elif p.auto_replace:
                base = [x for x in base if x.profile_id != p.id]
            kept = [(x.start, x.duration) for x in base if x.mode == PAUSE]
            pls = [x for x in got if x.mode != PAUSE or not overlaps(x.start, x.duration, kept)]
            if not pls:
                continue
            new_map[path] = copy.deepcopy(base) + pls
            added += len(pls)
        return new_map, added

    def _apply_fill(self, p, new_map: dict, batch: bool):
        """Один крок Ctrl+Z для всіх відео; профіль запам'ятовується як «остання плашка» (автоплашка)."""
        self.push_undo(batch=batch)
        for path, pls in new_map.items():
            if path == self.orig_video:
                self.project.placements = pls
            else:
                self._queue_placements[path] = pls
            self._queue_cleared.discard(path)
        self._ui_state["last_applied_profile_id"] = p.id
        self.selected_id = None
        self._rebind_pause()
        self.mark_dirty(); self.refresh_all(); self._refresh_queue_ui()

    # --- автоплашка: остання використана плашка сама стає на нові відео (Налаштування → Плашки) ---
    def last_applied_profile(self):
        if not self._settings.get("auto_banner", True):
            return None
        return self.profile_of(self._ui_state.get("last_applied_profile_id"))

    def auto_apply_banner(self, paths: list[str]):
        """Нові відео (перетягування, «+», відкриття): остання плашка — на кожне, у фоні (паузи мовлення
        шукає FFmpeg). Застосовується одним кроком Ctrl+Z і лише на відео, де досі немає жодної появи."""
        p = self.last_applied_profile()
        paths = [x for x in dict.fromkeys(paths) if x and x not in self._queue_cleared]
        if not p or not paths:
            return
        import time as _t
        self._auto_token = getattr(self, "_auto_token", 0) + 1
        token, self._auto_banner_busy = self._auto_token, True
        cur = self.orig_video
        paths.sort(key=lambda x: x != cur)                # спершу відкрите відео — його видно одразу

        def run():
            t0 = _t.perf_counter()
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=2) as ex:      # паузи мовлення — по 2 FFmpeg одночасно
                got = list(ex.map(lambda path: self.compute_fill(p, path, None, find_speech_pauses), paths))
            out = dict(zip(paths, got, strict=True))
            _log.info("Автоплашка «%s»: %d відео за %.2f с", p.name, len(paths), _t.perf_counter() - t0)
            self._auto_sig.done.emit((token, p.id, out))
        threading.Thread(target=run, name="auto-banner", daemon=True).start()
        self.statusBar().showMessage(f"Додаю плашку «{p.name}» на {len(paths)} відео…")

    def _on_auto_banner(self, res):
        token, pid, computed = res
        if token != getattr(self, "_auto_token", 0):
            return                                        # черга змінилась — запущено новіший підрахунок
        self._auto_banner_busy = False
        p = self.profile_of(pid)
        live = set(self._video_queue) | ({self.orig_video} if self.orig_video else set())
        # лише відео, що ще відкриті й досі порожні (користувач міг уже щось поставити чи очистити)
        computed = {k: v for k, v in computed.items()
                    if k in live and not self.placements_of(k) and k not in self._queue_cleared}
        if not p or not computed:
            self.statusBar().clearMessage(); return
        new_map, added = self._merge_fill(p, computed)
        if not added:
            self.statusBar().showMessage(f"Плашку «{p.name}» не додано: на відео немає місця", 5000); return
        self._apply_fill(p, new_map, len(self._video_queue) > 1)
        n = len(new_map)
        self.statusBar().showMessage(f"Плашку «{p.name}» додано на {n} відео · Ctrl+Z — прибрати", 6000)

    def _video_duration(self, path: str) -> float:
        """Довжина відео з черги (probe сам кешує, поки файл не змінився)."""
        return probe(path).duration

    def banner_box_frac(self, prof, scale: float) -> tuple[float, float]:
        """Розмір повного кадру плашки як частка кадру відео (ширина, висота) при масштабі scale."""
        W, H = self.video_size()
        try:
            bi = probe(prof.path); bw, bh = max(1, bi.width), max(1, bi.height)
        except Exception:
            bw, bh = 16, 9
        return scale, scale * W * bh / bw / max(1, H)

    @staticmethod
    def remembered_geometry(prof) -> tuple[float, float, float]:
        """(cx, cy, scale), з якими профіль використано востаннє (або значення самого профілю)."""
        lu = prof.last_used or {}
        return lu.get("cx", prof.cx), lu.get("cy", prof.cy), lu.get("scale", prof.scale)

    def add_placement_at(self, profile_id: str) -> bool:
        """Перетягування картки з бібліотеки на прев'ю (ЛКМ) або подвійний клік по картці: те саме, що
        «Додати на відео» → «На всю довжину відео» з налаштуваннями діалогу цього профілю, але без діалогу
        і ЗАМІСТЬ плашок, що вже стоять (у пачці — на всіх відео). Кілька різних плашок разом — через діалог.
        Позиція й розмір — з останнього використання профілю."""
        p = self.profile_of(profile_id)
        if not p or not self.info:
            return False
        if self.current_profile_id != p.id:
            self.current_profile_id = p.id; self.refresh_profiles()
        return self.fill_profile_full(p, replace_all=True) > 0

    def _pause_spans(self, exclude=()) -> list:
        """(start, duration) усіх Pause поточного відео, крім exclude (id)."""
        return [(q.start, q.duration) for q in self.project.placements if q.mode == PAUSE and q.id not in exclude]

    def _place_manual(self, start: float, duration: float, mode: str, extra=()) -> tuple[float, float] | None:
        """Ручне додавання / вставка / дублювання (core.timing): Pause — має закінчитися до останніх tail_guard() с
        відео й не накладатися на інші Pause (зсуваємо пізніше); Overlay — обрізається кінцем
        відео. extra — ще (start, duration) Pause, які додаються разом (вставка кількох). Відмова — рядок стану."""
        if not self.info:
            return start, duration
        if mode == PAUSE:
            placed = place_pause_free(start, duration, self._pause_spans() + list(extra), self.info.duration)
        else:
            placed = place_manual(start, duration, mode, self.info.duration)
        if placed is None:
            self.statusBar().showMessage(self.placement_refusal(mode), 5000)
        elif mode == PAUSE and abs(placed[0] - start) > 0.005:
            self.statusBar().showMessage(
                f"Pause зсунуто на {placed[0]:.2f} с, щоб не накладалась на іншу Pause", 4000)
        elif mode != PAUSE and placed[1] < duration - 0.005:
            self.statusBar().showMessage(f"Overlay обрізано кінцем відео: {placed[1]:g} с", 4000)
        return placed

    @staticmethod
    def placement_refusal(mode: str) -> str:
        if mode == PAUSE:
            return (f"Плашку не додано: Pause має закінчитися до останніх {tail_guard():g} с відео "
                    "і не накладатися на іншу Pause")
        return "Плашку не додано: відео закоротке"

    def delete_placement(self, pid):
        self.push_undo()
        self.project.placements = [p for p in self.project.placements if p.id != pid]
        self._rebind_pause()
        if not self.project.placements and self.orig_video:
            self._queue_cleared.add(self.orig_video)          # останню плашку видалено — експорт без плашок
        if self.selected_id == pid: self.selected_id = None
        self._ghost_visible = False
        self.mark_dirty(); self.refresh_all()

    def delete_selected(self):
        if getattr(self, "queue_list", None) is not None and self.queue_list.hasFocus() and self.queue_list.count():
            self.remove_from_queue(max(0, self.queue_list.currentRow()))         # Delete у списку черги
            return
        ids = [i for i in self.selected_ids if i != GHOST]
        if len(ids) > 1:
            self.push_undo()
            self.project.placements = [p for p in self.project.placements if p.id not in ids]
            self._rebind_pause()
            if not self.project.placements and self.orig_video:
                self._queue_cleared.add(self.orig_video)
            self.selected_id = None; self._ghost_visible = False
            self.mark_dirty(); self.refresh_all()
            self.statusBar().showMessage(f"Видалено {len(ids)} плашок. Ctrl+Z — відновити", 3000)
        elif self.selected_id and self.selected_id != GHOST: self.delete_placement(self.selected_id)

    def duplicate_placement(self, pid):
        p = self.placement_by_id(pid)
        if not p: return
        c = copy.deepcopy(p); c.id = new_id()
        placed = self._place_manual(round(p.start + p.duration + 0.5, 2), c.duration, c.mode)
        if placed is None:
            return
        c.start, c.duration = placed
        self.push_undo()
        self.project.placements.append(c); self.selected_id = c.id; self.mark_dirty(); self.refresh_all()

    def select_placement(self, pid):
        ids = self.selected_ids
        if pid and pid in ids and len(ids) > 1:          # клік по одній із вибраних (прев'ю) — вибір лишається
            self.set_selection(ids, pid)
        else:
            self.selected_id = pid
        p = self.placement_by_id(pid) if pid else None
        if p: self.current_profile_id = p.profile_id; self.refresh_profiles()
        self.refresh_all()

    def on_timeline_edit(self, pid): self.refresh_inspector(); self.mark_dirty()

