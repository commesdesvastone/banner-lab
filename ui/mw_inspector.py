"""Інспектор: зміна параметрів профілю/появи, хромакей, перетягування плашки.
(Частина MainWindow; методи працюють з тим самим self.)"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtMultimedia import QMediaPlayer

from core.models import PAUSE, BannerProfile
from core.timing import fit_before_tail, tail_guard
from .common import GHOST


class InspectorMixin:
    def placement_scope_profile(self):
        return self.selected_id is None or self.c_scope.currentData() == "profile"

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
        if name == "mode" and value != p.mode and self.info                 and fit_before_tail(p.start, p.duration, value, self.info.duration) is None:
            # Pause у захисному хвості / Overlay, що не доіграє до кінця відео — режим не змінюємо
            self.statusBar().showMessage(
                f"Режим не змінено: Pause не ставиться в останні {tail_guard():g} с відео" if value == PAUSE else
                "Режим не змінено: Overlay має доіграти до кінця відео — скоротіть появу або перенесіть раніше", 6000)
            QTimer.singleShot(0, self.refresh_inspector)          # повернути перемикач
            return
        group = [q for q in self.selected_placements() if q.id != GHOST and q is not p]
        if name == "start" and group:                     # кілька вибраних: зсуваємо всі на ту саму різницю
            delta = value - p.start
            for q in group:
                q.start = round(max(0.0, q.start + delta), 2)
        elif name in ("mode", "duration", "audio") and group:
            for q in group:
                if name == "mode" and self.info and fit_before_tail(q.start, q.duration, value, self.info.duration) is None:
                    continue
                setattr(q, name, value)
        setattr(p, name, value); self.mark_dirty()
        if name in ("mode", "profile_id", "start", "duration"): self.timeline.refresh()
        if name in ("profile_id",): self.current_profile_id = value; self.refresh_profiles(); self.refresh_all()

    def set_scoped(self, name, value):
        if self._updating: return
        if self.placement_scope_profile():
            p = self.cur_profile()
            if p: setattr(p, name, value); self.save_library_soon()
        else:
            for q in self.selected_placements() or [self.placement_by_id(self.selected_id)]:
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
        if isinstance(tgt, BannerProfile): self.library.save()
        self.mark_dirty()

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
            # один рядок, як у макеті: «Редагуєте: <профіль> на 00:12.40 · лише ця поява»
            pname = (self.profile_of(pl.profile_id).name if pl and self.profile_of(pl.profile_id) else
                     (prof.name if prof else ""))
            n_sel = len(self.selected_ids)
            if pl and n_sel > 1:
                self.lbl_param_info.setText(f"Вибрано <b style='color:#fff'>{n_sel} появ</b> · зміни тут і перетягування "
                                            f"на кадрі застосовуються до всіх вибраних")
            elif pl:
                m_ = int(pl.start // 60); tc = f"{m_:02d}:{pl.start - m_ * 60:05.2f}"
                scope = "лише ця поява" if not self.placement_scope_profile() else "для всіх появ профілю"
                self.lbl_param_info.setText(f"Редагуєте: <b style='color:#fff'>{pname}</b> на {tc} · {scope}")
            elif prof:
                hint = " · клікніть плашку на таймлайні, щоб змінити одну" if self.project.placements else \
                       " · «Додати на відео», щоб розставити"
                self.lbl_param_info.setText(f"Редагуєте: <b style='color:#fff'>{pname}</b> (для всіх появ){hint}")
            else:
                self.lbl_param_info.setText("Виберіть або додайте плашку в бібліотеці зліва.")
            # поля конкретної появи показуємо лише коли її вибрано
            if hasattr(self, "_form_place"):
                for wd in (self.c_prof, self._times_w, self.k_audio):
                    try: self._form_place.setRowVisible(wd, bool(pl))
                    except Exception: wd.setVisible(bool(pl))

            self.g_place.setEnabled(bool(pl) or bool(prof)); self.g_fx.setEnabled(bool(pl) or bool(prof))
            self.c_mode.setEnabled(bool(pl) or bool(prof))
            for wd in (self.c_prof, self.s_start, self.s_dur, self.dur_field, self.k_audio): wd.setEnabled(bool(pl))
            self.c_scope.setEnabled(bool(pl))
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
                self.s_x.setValue(r["cx"] * 100); self.s_y.setValue(r["cy"] * 100); self.s_scale.setValue(r["scale"] * 100)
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

