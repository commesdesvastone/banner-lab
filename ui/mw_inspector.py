"""Інспектор: зміна параметрів профілю/появи, хромакей, перетягування плашки.
(Частина MainWindow; методи працюють з тим самим self.)"""
import copy
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtMultimedia import QMediaPlayer

from core.models import PAUSE, REMEMBER_KEYS, BannerProfile, remember_use
from core.chroma import banner_width
from core.pattern import planned_times
from core.timing import cut_by_end, fit_before_tail, overlaps, place_manual, tail_guard
from .common import GHOST
from .timeline import fmt_time

_POS_KEYS = ("cx", "cy", "scale")


def _plural(n: int, one: str, few: str, many: str) -> str:
    """Українська множина: 1 поява, 2 появи, 5 появ."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def _set_inherit(pl, prof, key, value):
    """Значення, що збігається з профілем, лишаємо успадкованим (None) — тоді його зачіпають зміни профілю."""
    setattr(pl, key, None if value == getattr(prof, key, None) else value)


class InspectorMixin:
    def placement_scope_profile(self):
        """Панель завжди редагує вибір на таймлайні; профіль — лише коли нічого не вибрано (примара на кадрі)."""
        return self.selected_id is None or self.selected_id == GHOST

    def set_placement_attr(self, name, value):
        if self._updating: return
        p = self.placement_by_id(self.selected_id) if self.selected_id else None
        if not p:
            if name == "mode":
                prof = self.cur_profile()
                if prof:
                    prof.auto_mode = value
                    self.library.save()
            return
        if name == "mode" and value != p.mode and self.info and fit_before_tail(p.start, p.duration, value, self.info.duration) is None:
            # Pause у захисному хвості / Overlay після кінця відео — режим не змінюємо
            self.statusBar().showMessage(
                f"Режим не змінено: Pause має закінчитися до останніх {tail_guard():g} с відео" if value == PAUSE else
                "Режим не змінено: поява стоїть після кінця відео — перенесіть раніше", 6000)
            QTimer.singleShot(0, self.refresh_inspector)          # повернути перемикач
            return
        group = [q for q in self.selected_placements() if q.id != GHOST and q is not p]
        if name in ("start", "duration", "mode") and self.info and self._pause_conflict(p, group, name, value):
            self.statusBar().showMessage(
                f"Не змінено: Pause має закінчитися до останніх {tail_guard():g} с відео "
                "і не накладатися на іншу Pause", 6000)
            QTimer.singleShot(0, self.refresh_inspector)
            return
        if any(getattr(q, name) != value for q in [p, *group]):
            self.edit_undo(name)
        if name == "start" and group:                     # кілька вибраних: зсуваємо всі на ту саму різницю
            delta = value - p.start
            for q in group:
                q.start = round(max(0.0, q.start + delta), 2)
        elif name in ("mode", "duration", "audio") and group:
            for q in group:
                if name == "mode" and self.info and fit_before_tail(q.start, q.duration, value, self.info.duration) is None:
                    continue
                setattr(q, name, value)
        setattr(p, name, value)
        if name in ("start", "duration", "mode") and self._trim_overlays([p] + group):
            QTimer.singleShot(0, self.refresh_inspector)      # показати обрізану тривалість
        self.mark_dirty()
        if name in ("mode", "profile_id", "start", "duration"): self.timeline.refresh()
        if name in ("profile_id",): self.current_profile_id = value; self.refresh_profiles(); self.refresh_all()

    def _trim_overlays(self, pls) -> bool:
        """Overlay, що виходить за кінець відео, обрізаємо кінцем відео (core.timing.place_manual)."""
        changed = False
        for q in pls:
            placed = place_manual(q.start, q.duration, q.mode, self.info.duration) if self.info and q.mode != PAUSE else None
            if placed and placed != (q.start, q.duration):
                q.start, q.duration = placed; changed = True
        return changed

    def _pause_conflict(self, p, group: list, name: str, value) -> bool:
        """Чи порушить зміна старту / тривалості / режиму правила Pause: закінчитися до захисного хвоста
        і не накладатися на іншу Pause (core.timing)."""
        vd = self.info.duration
        spans = []
        for q in [p] + group:
            s0, d0, m0 = q.start, q.duration, q.mode
            if name == "start":
                s0 = value if q is p else round(max(0.0, q.start + value - p.start), 2)
            elif name == "duration":
                d0 = value
            elif q is p or fit_before_tail(q.start, q.duration, value, vd) is not None:
                m0 = value
            spans.append((q.id, s0, d0, m0))
        ids = {i for i, *_ in spans}
        others = self._pause_spans(exclude=ids)
        for i, s0, d0, m0 in spans:
            if m0 != PAUSE:
                continue
            if fit_before_tail(s0, d0, PAUSE, vd) is None:
                return True
            rest = others + [(s1, d1) for j, s1, d1, m1 in spans if j != i and m1 == PAUSE]
            if overlaps(s0, d0, rest):
                return True
        return False

    def set_scoped(self, name, value):
        if self._updating: return
        if self.placement_scope_profile():
            p = self.cur_profile()
            if p: setattr(p, name, value); self.save_library_soon()
        else:
            pls = self.selected_placements() or [self.placement_by_id(self.selected_id)]
            if any(getattr(q, name) != value for q in pls):
                self.edit_undo(name)
            for q in pls:
                setattr(q, name, value)
        if name in ("bg_dim", "bg_dim_fade"):
            self._dim_preview_active = True
            QTimer.singleShot(2500, lambda: (setattr(self, "_dim_preview_active", False), self._refresh_preview_now()))
        self.mark_dirty(); self.rerender_layers()
        self._refresh_preview_now()

    def _refresh_preview_now(self):
        if not self.info: return
        busy = (self.main_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState) or bool(self.pause_ctx)
        self.update_layers(self.cur_time(), busy)

    def set_profile_attr(self, name, value):
        if self._updating: return
        p = self.cur_profile()
        if not p: return
        setattr(p, name, value); self.save_library_soon(); self.mark_dirty(); self.refresh_inspector(); self.rerender_layers()

    def save_library_soon(self):
        """Відкладений запис library.json: слайдери не пишуть файл на кожен крок."""
        self._lib_save_timer.start()

    def rerender_layers(self):
        for lay in self.layers.values(): lay.render(); lay.apply_geometry()

    def key_check_source(self):
        """Що показує «Перевірка ключа»: поточна плашка в розмірі експорту, на поточному кадрі шару."""
        prof = self.cur_profile()
        if not prof or not prof.path or not os.path.exists(prof.path):
            return None
        lay = self.layers.get(prof.id)
        kw = lay.key_width() if lay else 0
        if not kw:
            kw = banner_width(self.video_size()[0], prof.scale)
        t = lay.file_time if lay else 0.0
        return (prof.path, t, prof.key_enabled, prof.key_color, prof.intensity, prof.shadows, kw)

    def current_item_pos(self, pid) -> tuple[float, float]:
        p = self.placement_by_id(pid)
        prof = self.profile_of(p.profile_id) if p else self.cur_profile()
        if p and prof:
            r = p.resolved(prof); return r["cx"], r["cy"]
        return (prof.cx, prof.cy) if prof else (0.5, 0.5)

    def _move_target(self, pid):
        p = self.placement_by_id(pid)
        return self.cur_profile() if (pid == GHOST or self.placement_scope_profile()) else p

    def _group_for(self, pid) -> list:
        """Кілька вибраних появ і тягнуть одну з них — рухаються/масштабуються всі вибрані."""
        ids = self.selected_ids
        if pid in ids and len(ids) > 1:
            return [p for p in self.selected_placements() if p.id != GHOST]
        return []

    def on_item_moved(self, pid, cx, cy):
        group = self._group_for(pid)
        if group:
            lead = self.placement_by_id(pid); prof = self.profile_of(lead.profile_id)
            if prof:
                r = lead.resolved(prof); dx, dy = cx - r["cx"], cy - r["cy"]
                for q in group:
                    pq = self.profile_of(q.profile_id)
                    if pq:
                        rq = q.resolved(pq)
                        q.cx, q.cy = max(0.0, min(1.0, rq["cx"] + dx)), max(0.0, min(1.0, rq["cy"] + dy))
                for lay in self.layers.values(): lay.apply_geometry()
                self.refresh_inspector()
            return
        tgt = self._move_target(pid)
        if tgt: tgt.cx, tgt.cy = max(0.0, min(1.0, cx)), max(0.0, min(1.0, cy)); self.refresh_inspector()

    def on_item_move_finished(self, pid):
        tgt = self._move_target(pid)
        if isinstance(tgt, BannerProfile):
            self.library.save(); self._gesture = None; self.mark_dirty()
        else:
            self.finish_gesture()

    def on_item_scaled(self, pid, scale):
        group = self._group_for(pid)
        if group:
            lead = self.placement_by_id(pid); prof = self.profile_of(lead.profile_id)
            if prof:
                k = scale / max(1e-6, lead.resolved(prof)["scale"])
                for q in group:
                    pq = self.profile_of(q.profile_id)
                    if pq:
                        q.scale = max(0.02, min(3.0, q.resolved(pq)["scale"] * k))
                self.refresh_inspector(); self.rerender_layers(); self.mark_dirty()
            return
        tgt = self._move_target(pid)
        if tgt:
            tgt.scale = scale
            if isinstance(tgt, BannerProfile): self.save_library_soon()
            self.refresh_inspector(); self.rerender_layers(); self.mark_dirty()

    def toggle_eyedrop(self, on):
        self.eyedrop = on
        # піпетці потрібен НЕочищений кадр — просимо його у плеєра
        for lay in self.layers.values():
            lay.last = None
            lay.render()
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)
        self.lbl_hint.setText("Клацніть по зеленому фону банера у вікні перегляду." if on else "Тягніть банер у прев'ю (магніт до центру), коліщатко — розмір.")

    def on_color_picked(self, hexcolor):
        self.b_pip.setChecked(False); p = self.cur_profile()
        if p: p.key_color = hexcolor; p.key_enabled = True; self.library.save(); self.mark_dirty(); self.refresh_inspector(); self.rerender_layers()

    def reset_key(self):
        p = self.cur_profile()
        if p: p.key_color, p.intensity, p.shadows, p.key_enabled = "#00FF00", 34, 0, True; self.library.save(); self.refresh_inspector(); self.rerender_layers()

    def refresh_all(self):
        self._sig = None; self.refresh_inspector(); self.timeline.refresh(); self.update_title()

    def refresh_inspector(self):
        self._updating = True
        try:
            pl = self.placement_by_id(self.selected_id) if self.selected_id else None
            prof = self.cur_profile()
            self._update_insp_header(pl, prof)
            # поля конкретної появи показуємо лише коли її вибрано
            if hasattr(self, "_form_place"):
                changed = bool(pl) and self._selection_changed(self._sel_for_edit())
                for wd, on in ((self.k_audio, bool(pl)), (self.lbl_pos_hint, bool(pl)),
                               (self._pos_row, bool(pl)), (self.b_edit_ban, bool(pl))):
                    try: self._form_place.setRowVisible(wd, on)
                    except Exception: wd.setVisible(on)
                # проста сторінка інспектора: «так само всюди» — лише після змін
                self._times_w.setVisible(bool(pl)); self.apply_card.setVisible(changed)

            self.g_place.setEnabled(bool(pl)); self.g_fx.setEnabled(bool(pl))
            if hasattr(self, "g_newdef"):            # нічого не вибрано: налаштування профілю для нових плашок
                self.g_place.setVisible(bool(pl))
                self.g_newdef.setVisible(not pl and bool(prof))
                self.lbl_insp_empty.setVisible(not pl and not prof)
                if not pl and prof:
                    self._fill_new_defaults(prof)
            self.seg_mode.setVisible(bool(pl))
            self.c_mode.setEnabled(bool(pl))
            for wd in (self.c_prof, self.s_start, self.s_dur, self.dur_field, self.k_audio): wd.setEnabled(bool(pl))
            self.b_edit_ban.setEnabled(bool(prof))
            if pl:
                self.c_mode.setCurrentIndex(0 if pl.mode == PAUSE else 1); self.c_prof.setCurrentIndex(max(0, self.c_prof.findData(pl.profile_id)))
                max_d = self._banner_max_dur(self.profile_of(pl.profile_id))   # довжина кліпу саме цієї плашки: без зациклення
                self.dur_field.set_max(max_d)            # межа поля, сірі пресети, «Макс», повзунок
                if max_d is not None and pl.duration > max_d:
                    pl.duration = max_d
                self.s_start.setValue(pl.start); self.s_dur.setValue(pl.duration); self.k_audio.setChecked(pl.plays_audio)
            elif prof:
                self.c_mode.setCurrentIndex(0 if getattr(prof, "auto_mode", PAUSE) == PAUSE else 1)
                self.c_prof.setCurrentIndex(max(0, self.c_prof.findData(prof.id)))
            src = pl if (pl and not self.placement_scope_profile()) else None
            if prof:
                r = pl.resolved(prof) if src else dict(cx=prof.cx, cy=prof.cy, scale=prof.scale, rotation=prof.rotation, fade_in=prof.fade_in, fade_out=prof.fade_out,
                                                        anim_type=getattr(prof, "anim_type", "none"), anim_dur=getattr(prof, "anim_dur", 0.25),
                                                        bg_dim=getattr(prof, "bg_dim", 0), bg_dim_fade=getattr(prof, "bg_dim_fade", 0.25),
                                                        bg_zoom=getattr(prof, "bg_zoom", False), bg_zoom_pct=getattr(prof, "bg_zoom_pct", 4.0))
                self.s_rot.setValue(r["rotation"]); self.s_fi.setValue(r["fade_in"]); self.s_fo.setValue(r["fade_out"])
                self.c_anim.setCurrentIndex(max(0, self.c_anim.findData(r.get("anim_type", "none"))))
                self.s_anim_dur.setValue(float(r.get("anim_dur", 0.25)))
                dim_v = int(r.get("bg_dim", 0))
                self.sl_dim.setValue(dim_v); self.sb_dim.setValue(dim_v)
                self.s_dim_fade.setValue(float(r.get("bg_dim_fade", 0.25)))
                bz = bool(r.get("bg_zoom", False))
                self.k_bg_zoom.setChecked(bz)
                self.s_bg_zoom.setValue(float(r.get("bg_zoom_pct", 4.0)))
                self.s_bg_zoom.setEnabled(bz)
            self.g_key.setEnabled(bool(prof))
            if prof:
                self.lbl_key_h.setText(f"ХРОМАКЕЙ · {prof.name}"); self.k_key.setChecked(prof.key_enabled)
                self.sw.setStyleSheet(f"background:{prof.key_color}; border:1px solid #3e364d; border-radius:4px;"); self.lbl_hex.setText(prof.key_color)
                for sl, sb, val in ((self.sl_int, self.sb_int, prof.intensity), (self.sl_sh, self.sb_sh, prof.shadows)):
                    sl.setValue(val); sb.setValue(val); sl.setEnabled(prof.key_enabled); sb.setEnabled(prof.key_enabled)
                self.b_pip.setEnabled(prof.key_enabled)
        finally: self._updating = False
        if hasattr(self, "sync_inspector_visible"):
            self.sync_inspector_visible()

    # --- заголовок і картка «так само всюди» ---
    def _profile_pls_here(self, prof_id: str) -> list:
        return sorted((q for q in self.project.placements if q.profile_id == prof_id), key=lambda q: q.start)

    def _profile_pls_everywhere(self, prof_id: str) -> list:
        """Усі появи профілю: поточне відео + інші відео пачки (кожна — (шлях, поява))."""
        out = [(self.orig_video, q) for q in self.project.placements if q.profile_id == prof_id]
        for path in self._video_queue:
            if path != self.orig_video:
                out += [(path, q) for q in self._queue_placements.get(path, []) if q.profile_id == prof_id]
        return out

    def _update_insp_header(self, pl, prof):
        sel = [q for q in self.selected_placements() if q.id != GHOST]
        self._snapshot_selection(sel)
        if not pl:
            if prof:
                self.lbl_param_info.setText(f"Налаштування для нових плашок · {prof.name}")
                self.lbl_sel_sub.setText("Щоб змінити плашку на відео — клацніть її на таймлайні "
                                         "(Ctrl/Shift+клік або рамка — кілька).")
            else:
                self.lbl_param_info.setText("Виберіть плашку на таймлайні")
                self.lbl_sel_sub.setText("Клацніть по плашці (Ctrl/Shift+клік або рамка — кілька).")
            return
        pp = self.profile_of(pl.profile_id) or prof
        name = pp.name if pp else "Плашка"
        here = self._profile_pls_here(pl.profile_id)
        k = len(here); m = len(self._profile_pls_everywhere(pl.profile_id))
        video = os.path.basename(self.orig_video) if self.orig_video else ""
        if len(sel) > 1:
            self.lbl_param_info.setText(f"Вибрано {len(sel)} {_plural(len(sel), 'появу', 'появи', 'появ')}")
            t0 = min(q.start for q in sel); t1 = max(q.start + q.duration for q in sel)
            self.lbl_sel_sub.setText(f"{video} · {fmt_time(t0)} – {fmt_time(t1)}")
            self.lbl_apply.setText(f"Зараз змінюються лише вибрані {len(sel)} {_plural(len(sel), 'поява', 'появи', 'появ')}. "
                                   "Хочеш так само всюди?")
        else:
            n = next((i for i, q in enumerate(here, 1) if q.id == pl.id), 1)
            self.lbl_param_info.setText(f"{name} · поява {n} з {k}")
            self.lbl_sel_sub.setText(f"{video} · {fmt_time(pl.start)} – {fmt_time(pl.start + pl.duration)}")
            self.lbl_apply.setText("Зараз змінюється лише ця поява. Хочеш так само всюди?")
        short = name if len(name) <= 16 else name[:15].rstrip() + "…"
        self.b_apply_all.setText(f"Застосувати до всіх {m} {_plural(m, 'появи', 'появ', 'появ')} «{short}»")
        self.b_apply_all.setToolTip(f"Позиція, розмір, режим, тривалість і ефекти цієї появи — для всіх {m} появ «{name}» "
                                    "на всіх відео пачки; так само будуть і нові появи")
        self.b_apply_video.setText(f"Лише на цьому відео ({k})")
        self.b_apply_video.setVisible(m != k)          # одне відео — друга кнопка нічого не додає
        self.b_revert.setEnabled(self._selection_changed(sel))

    def _snapshot_selection(self, sel: list):
        """Стан вибраних появ у момент вибору — для «Скасувати зміни»."""
        ids = tuple(q.id for q in sel)
        if ids != getattr(self, "_sel_snap_ids", ()):
            self._sel_snap_ids = ids
            self._sel_snap = {q.id: copy.deepcopy(q) for q in sel}

    def _selection_changed(self, sel: list) -> bool:
        snap = getattr(self, "_sel_snap", {})
        return any(q.id in snap and q.to_dict() != snap[q.id].to_dict() for q in sel)

    def _sel_for_edit(self) -> list:
        sel = [q for q in self.selected_placements() if q.id != GHOST]
        if not sel and self.selected_id and self.selected_id != GHOST:
            p = self.placement_by_id(self.selected_id)
            sel = [p] if p else []
        return sel

    def _after_bulk_edit(self, msg: str):
        self.mark_dirty(); self.rerender_layers(); self.refresh_all(); self._refresh_queue_ui()
        self._refresh_preview_now()
        self.statusBar().showMessage(msg, 6000)

    def center_selection(self):
        """«Центрувати»: вибрані плашки в центр кадру, розмір не змінюється. Один Ctrl+Z."""
        sel = self._sel_for_edit()
        if not sel:
            return
        self.push_undo()
        for q in sel:
            prof = self.profile_of(q.profile_id)
            if prof:
                _set_inherit(q, prof, "cx", 0.5); _set_inherit(q, prof, "cy", 0.5)
        self._after_bulk_edit("Плашку поставлено в центр кадру" if len(sel) == 1 else
                              f"{len(sel)} {_plural(len(sel), 'плашку', 'плашки', 'плашок')} поставлено в центр кадру")

    # --- «Поява» без вибору: налаштування профілю для нових плашок ---
    def _fill_new_defaults(self, prof):
        """Значення з профілю (library.json): режим, тривалість, таймінги, остання позиція."""
        self._set_nd_mode(getattr(prof, "auto_mode", PAUSE))
        max_d = self._banner_max_dur(prof)
        self.s_nd_dur.setMaximum(max_d if max_d else 3600)
        self.s_nd_dur.setValue(prof.default_duration)
        self.s_nd_start.setValue(prof.auto_start)
        self.s_nd_interval.setValue(prof.auto_interval)
        self._fill_nd_times(prof)
        lu = prof.last_used or {}
        cx, cy, sc = (float(lu.get(k, getattr(prof, k))) for k in _POS_KEYS)
        self.lbl_nd_pos.setText(f"X {cx * 100:.0f}% · Y {cy * 100:.0f}% · розмір {sc * 100:.0f}%")
        self.b_nd_reset_pos.setEnabled(any(k in lu for k in _POS_KEYS))

    def _fill_nd_times(self, prof):
        """«Появи: 5, 15, 25 с» — таймінги на поточному відео."""
        self.lbl_nd_times.setText(planned_times(prof, self.info.duration, self._banner_max_dur(prof),
                                                self._kept_pauses(prof, self.orig_video)) if self.info else "")

    def set_new_default(self, name, value):
        """Зміна налаштування для нових плашок: пишемо в профіль; наявні появи не чіпаємо."""
        if self._updating: return
        prof = self.cur_profile()
        if not prof or (self.selected_id and self.placement_by_id(self.selected_id)):
            return
        setattr(prof, name, value); self.save_library_soon()
        self._fill_nd_times(prof)
        if name == "auto_mode":
            self.refresh_profiles()                             # підпис картки: «Pause · 6 с»

    def reset_new_default_position(self):
        """Нові плашки — у типову позицію профілю: забути позицію й розмір останньої появи."""
        prof = self.cur_profile()
        if not prof: return
        prof.last_used = {k: v for k, v in (prof.last_used or {}).items() if k not in _POS_KEYS}
        self.library.save(); self.refresh_inspector()
        self.statusBar().showMessage("Нові плашки стануть у типову позицію профілю", 3000)

    def reset_selection_position(self):
        """«Скинути позицію»: позиція й розмір — як збережено в профілі (останнє використання),
        а якщо нічого не збережено — типові значення профілю. Один Ctrl+Z."""
        sel = self._sel_for_edit()
        if not sel:
            return
        self.push_undo()
        for q in sel:
            prof = self.profile_of(q.profile_id)
            if prof:
                lu = prof.last_used or {}
                for key in _POS_KEYS:
                    _set_inherit(q, prof, key, lu.get(key, getattr(prof, key)))
        self._after_bulk_edit("Позицію й розмір скинуто до збережених у профілі")

    def revert_selection_changes(self):
        """«Скасувати зміни»: вибрані появи — такі, якими були в момент вибору. Один Ctrl+Z."""
        sel = self._sel_for_edit()
        snap = getattr(self, "_sel_snap", {})
        changed = [q for q in sel if q.id in snap and q.to_dict() != snap[q.id].to_dict()]
        if not changed:
            self.statusBar().showMessage("Змін немає — нічого скасовувати", 4000)
            return
        self.push_undo()
        for q in changed:
            src = snap[q.id]
            for key, val in src.to_dict().items():
                setattr(q, key, copy.deepcopy(val))
        self._after_bulk_edit(f"Зміни скасовано: {len(changed)} {_plural(len(changed), 'поява', 'появи', 'появ')}")

    def apply_selection_to_profile(self, all_videos: bool = True):
        """Скопіювати позицію, розмір, режим, тривалість і ефекти головної вибраної появи на всі появи цього
        профілю: на всіх відео пачки (all_videos) або лише на поточному. all_videos — ще й зберегти як типові
        для нових появ. Режим/тривалість, що не вміщаються за правилами хвоста, пропускаємо. Один Ctrl+Z."""
        lead = self.placement_by_id(self.selected_id) if self.selected_id and self.selected_id != GHOST else None
        prof = self.profile_of(lead.profile_id) if lead else None
        if not lead or not prof:
            return
        r = lead.resolved(prof)
        targets = self._profile_pls_everywhere(prof.id) if all_videos else \
            [(self.orig_video, q) for q in self.project.placements if q.profile_id == prof.id]
        multi_video = all_videos and len({p for p, _ in targets}) > 1
        self.push_undo(batch=multi_video)
        skipped = 0
        # обрізана кінцем відео: іншим появам — повна (типова) тривалість, а не залишок
        cut = bool(self.info) and cut_by_end(lead.start, lead.duration, lead.mode, self.info.duration)
        dur = max(lead.duration, prof.default_duration) if cut else lead.duration
        videos = set()
        for path, q in targets:
            videos.add(path)
            if q is lead:
                continue
            for key in REMEMBER_KEYS:
                if key == "audio":
                    q.audio = lead.audio
                elif key in r:
                    _set_inherit(q, prof, key, r[key])
            vdur = (self.info.duration if self.info else 0.0) if path == self.orig_video else self._video_duration(path)
            fitted = fit_before_tail(q.start, dur, lead.mode, vdur) if vdur else dur
            if fitted is None:
                skipped += 1
                continue
            if lead.mode == PAUSE:
                same = self.project.placements if path == self.orig_video else self._queue_placements.get(path, [])
                if overlaps(q.start, dur, [(x.start, x.duration) for x in same if x is not q and x.mode == PAUSE]):
                    skipped += 1
                    continue
            q.mode, q.duration = lead.mode, fitted
        if all_videos and remember_use(prof, lead, cut):
            self.library.save(); self.refresh_profiles()
        n = len(targets)
        msg = (f"Застосовано до {n} {_plural(n, 'появи', 'появ', 'появ')} «{prof.name}»"
               + (f" на {len(videos)} відео" if len(videos) > 1 else "")
               + ("; так само будуть і нові появи" if all_videos else ""))
        if skipped:
            msg += f". Режим/тривалість не змінено для {skipped} (не вміщаються: кінець відео або інша Pause)"
        self._sel_snap_ids = ()                    # застосовано — новий «початковий» стан для «Скасувати зміни»
        self._after_bulk_edit(msg)
