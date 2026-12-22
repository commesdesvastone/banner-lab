"""Відео і відтворення: плеєр, проксі, перемотування, Pause, шари плашок.
(Частина MainWindow; методи працюють з тим самим self.)"""
import copy
import os
from PySide6.QtCore import Qt, QUrl, QTimer, QSizeF
from PySide6.QtWidgets import (QFileDialog)
from PySide6.QtMultimedia import QMediaPlayer

from core import bgpool
from core.models import PAUSE
from core.timing import (banner_envelope, banner_opacity, banner_y_offset, dim_factor, output_duration,
                         output_time, pause_windows, source_at, visible_window)
from core.probe import probe
from core.proxy import needs_proxy
from .timeline import fmt_time
from .preview import BannerLayer
from .dialogs import show_notice
from .common import VIDEO_FILTER, GHOST, parse_time


class PlaybackMixin:
    def set_center_guides(self, vx: bool, hy: bool):
        W, H = self.video_size()
        if vx: self.guide_v.setLine(W / 2.0, 0, W / 2.0, H); self.guide_v.show()
        else: self.guide_v.hide()
        if hy: self.guide_h.setLine(0, H / 2.0, W, H / 2.0); self.guide_h.show()
        else: self.guide_h.hide()

    def open_video(self):
        path, _ = QFileDialog.getOpenFileName(self, "Відеоролик", "", VIDEO_FILTER)
        if path:
            self.open_single_video(path)

    def load_video(self, path, placements: list | None = None):
        """Відкрити відео в редакторі. placements — плашки цього відео (None — лишити поточні: так відкриваються
        проєкт і автозбереження, де плашки вже в self.project). Під час переходу на ІНШЕ відео (окреме відео,
        пачка, черга) викликач передає плашки саме цього відео або [] — щоб на таймлайні не лишались плашки
        попереднього ролика. Повертає False, якщо файл не відкрився (стан редактора не змінено)."""
        self._analyze_first([path], False)                   # ffprobe — у фоні: вікно не зависає
        try: info = probe(path)
        except Exception as e:
            show_notice(self, "Помилка відео", f"{os.path.basename(path)}\n{e}", "error"); return False
        if not info.has_video:
            show_notice(self, "Відео", "У файлі немає відеодоріжки.", "warn"); return False
        self.stop_pause(); self.info = info; self.project.video_path = path
        if placements is not None:
            self.project.placements = copy.deepcopy(placements); self.selected_id = None
        self._switch_history(self.orig_video, path)          # у кожного відео пачки своя історія Ctrl+Z
        self.orig_video = path; self.apply_main_source(path, 0, False)
        self.video_item.setSize(QSizeF(info.width, info.height)); self.scene.setSceneRect(0, 0, info.width, info.height)
        self.safe_zone.set_size(info.width, info.height)
        self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self.lbl_video_title.setText(os.path.basename(path)); self.set_empty_state(False)
        QTimer.singleShot(0, self._fit_preview)
        self.timeline.set_strip(None); self._request_strip(path)
        if hasattr(self, "queue_list"): self._refresh_queue_ui()
        self.lbl_info.setText("")
        self.btn_clear_v.setEnabled(True)
        self.done_pauses.clear()
        if self.tl_wrap.isVisible():
            QTimer.singleShot(0, lambda: self.timeline.fit(max(300, self.tl_scroll.viewport().width())))
        self._warm_media([path])
        self.mark_dirty(); self.refresh_all()
        return True

    def clear_video(self):
        """Кнопка «Закрити відео»: прибрати відкрите відео з редактора (у пачці — з черги, відкриється наступне).
        Ctrl+Z повертає його з плашками."""
        if not self.info and not self.project.video_path: return
        has_q = len(self._video_queue) > 1
        self.remove_from_queue(self._queue_idx if has_q else 0)

    def _close_current_video(self):
        """Порожній стан редактора (без відео), як на старті. Історію Ctrl+Z не чіпає."""
        self.stop_pause(); self._preroll = False
        self.main_player.stop(); self.main_player.setSource(QUrl())
        self.info = None; self.project.video_path = ""; self.orig_video = ""
        self.project.placements.clear(); self.selected_id = None
        for lay in list(self.layers.values()): lay.dispose()
        self.layers.clear()
        self.scene.setSceneRect(0, 0, 0, 0)
        self.lbl_video_title.setText(""); self.set_empty_state(True); self.timeline.set_strip(None)
        self._refresh_queue_ui(); self.pause_badge.hide()
        self.lbl_info.setText(""); self.btn_clear_v.setEnabled(False)
        self.btn_play.setIcon(self._ico_play); self.update_time_label(0.0)
        self.timeline.set_playhead(0.0)

    def apply_main_source(self, path, pos_ms, resume):
        use = path
        if self.k_fast.isChecked() and self.info and needs_proxy(path, self.info.width, self.info.height, self.info.duration):
            pp = self.proxies.path_for(path, "main")
            if pp: use = pp
            else: self.proxies.request(path, "main", self.info.has_audio)
        self._pending = (int(pos_ms), resume)
        self.main_player.setSource(QUrl.fromLocalFile(use))

    def _on_proxy_status(self, text: str):
        """Фонова робота не перебиває й не стирає повідомлень про дії користувача («Видалено… Ctrl+Z — відновити»)."""
        cur = self.statusBar().currentMessage()
        if not cur or cur.startswith("⚡"):
            self.statusBar().showMessage(text)

    def on_proxy_ready(self, src, kind, dst):
        self._sig = None
        if kind == "main" and src == self.orig_video and self.k_fast.isChecked():
            playing = self.main_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            self.apply_main_source(src, self.main_player.position(), playing)
            self.statusBar().showMessage("Швидке прев'ю готове", 3000)

    def on_fast_toggled(self, on):
        self.proxies.enabled = on
        if self.orig_video and self.info:
            playing = self.main_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            self.apply_main_source(self.orig_video, self.main_player.position(), playing)
        self._sig = None

    def _finish_preroll(self):
        if self._preroll:
            self._preroll = False; self.main_player.pause()
            self.main_audio.setMuted(False); self.btn_play.setIcon(self._ico_play)

    def on_media_status(self, st):
        MS = QMediaPlayer.MediaStatus
        if st == MS.EndOfMedia:
            self.btn_play.setIcon(self._ico_play)
        elif st in (MS.LoadedMedia, MS.BufferedMedia) and getattr(self, "_pending", None):
            pos, resume = self._pending; self._pending = None
            self.main_player.setPosition(pos)
            if resume:
                self._preroll = False; self.main_audio.setMuted(False); self.main_player.play()
            else:
                self._preroll = True; self.main_audio.setMuted(True); self.main_player.play()
                QTimer.singleShot(80, self._finish_preroll)

    def toggle_play(self):
        if not self.info: return
        if self._preroll:
            self._preroll = False; self.main_audio.setMuted(False)
        if self.pause_ctx:
            self._toggle_pause_run(); return
        if self.main_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.main_player.pause(); self.btn_play.setIcon(self._ico_play)
        else:
            if self.main_player.position() >= self.info.duration * 1000 - 100: self.seek(0)
            if self.pause_ctx:                    # на початку ролика стоїть Pause
                self._toggle_pause_run(); return
            self.main_player.play(); self.btn_play.setIcon(self._ico_pause)

    def _toggle_pause_run(self):
        """Play/pause, коли плейхед усередині Pause: відео стоїть, плашка зупиняється / йде далі з того ж місця."""
        p = self.pause_ctx
        if self._pause_running:
            self._pause_off = self._pause_local(); self._pause_running = False
            self.pause_timer.stop(); self.btn_play.setIcon(self._ico_play)
            return
        rem = p.duration - self._pause_off
        if rem <= 0.01:
            self.end_pause(); self.btn_play.setIcon(self._ico_pause); return
        self._pause_running = True; self.pause_clock.start()
        self.pause_timer.start(int(rem * 1000)); self.btn_play.setIcon(self._ico_pause)

    # --- час готового відео (Pause подовжують ролик; та сама математика, що в експорті: core/timing.py) ---
    def playable_pauses(self) -> list:
        """Pause, що будуть у готовому відео (як в експорті: є файл плашки, тривалість > 0, у межах відео)."""
        if not self.info: return []
        res = []
        for q in self.project.placements:
            if q.mode != PAUSE or q.duration <= 0 or q.start >= self.info.duration: continue
            pr = self.profile_of(q.profile_id)
            if pr is not None and os.path.exists(pr.path): res.append(q)
        return res

    def out_duration(self) -> float:
        """Довжина готового ролика: відео + усі Pause."""
        if not self.info: return 0.0
        return output_duration(self.info.duration, [(q.start, q.duration) for q in self.playable_pauses()])

    def _pause_local(self) -> float:
        """Скільки секунд поточна пауза вже йде (з урахуванням старту з середини)."""
        p = self.pause_ctx
        if not p: return 0.0
        run = self.pause_clock.elapsed() / 1000.0 if self._pause_running else 0.0
        return min(p.duration, self._pause_off + run)

    def cur_out_time(self) -> float:
        """Плейхед у часі готового ролика."""
        return self.cur_time() + self._output_shift_now(self.playable_pauses())

    def seek(self, t, throttle: bool = False):
        """t — час ГОТОВОГО ролика (як на лінійці таймлайна). Усередині Pause відео стоїть на її кадрі,
        а плашка — на відповідній секунді; play продовжує плашку звідти."""
        if not self.info: return
        was_playing = (self.main_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
                       or (self.pause_ctx is not None and self._pause_running))
        self.stop_pause()
        pauses = self.playable_pauses(); spans = [(q.start, q.duration) for q in pauses]
        T = max(0.0, min(t, output_duration(self.info.duration, spans)))
        src, idx, off = source_at(T, spans)
        src = max(0.0, min(src, self.info.duration))
        if not throttle or self._scrub_timer.elapsed() >= 35:
            self.main_player.setPosition(int(src * 1000))
            self._scrub_timer.restart()
        self.done_pauses = {q.id for q, (_a, b) in zip(pauses, pause_windows(spans), strict=True) if b <= T + 1e-6}
        if idx is not None:
            self.start_pause(pauses[idx], off, run=was_playing)
        elif was_playing and self.main_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self.main_player.play()
        self._tick_pos = src
        self.update_layers(src, False); self.timeline.set_playhead(T); self.update_time_label(T)

    def nav_key(self, e):
        """← / → — кадр назад / вперед, з Shift — секунда, Home / End — початок / кінець (час готового ролика)."""
        K, step = Qt.Key, 1.0 / max(1.0, (self.info.fps if self.info else 0) or 30.0)
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier: step = 1.0
        now = self.cur_out_time() if self.info else 0.0
        target = {K.Key_Left: now - step, K.Key_Right: now + step,
                  K.Key_Home: 0.0, K.Key_End: self.out_duration()}.get(e.key())
        if target is None or not self.info or e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            e.ignore(); return
        self.stop_pause(); self.main_player.pause(); self.btn_play.setIcon(self._ico_play)
        self.seek(target); e.accept()

    def update_time_label(self, t):
        txt = fmt_time(t)
        if not self.ed_time.hasFocus() and self.ed_time.text() != txt: self.ed_time.setText(txt)
        total = self.out_duration()
        tot = "/ " + fmt_time(total)
        if self.lbl_total.text() != tot: self.lbl_total.setText(tot)
        if not self._slider_scrubbing and total > 0:
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(int(max(0.0, min(1.0, t / total)) * 1000))
            self.seek_slider.blockSignals(False)

    def goto_time(self):
        t = parse_time(self.ed_time.text())
        if t is None or not self.info:
            self.statusBar().showMessage("Невірний час. Приклади: 12.5 · 1:23", 4000); self.update_time_label(self.cur_out_time()); return
        t = min(t, self.out_duration())
        self.ed_time.clearFocus(); self.seek(t)

    def tick(self):
        if not self.info: return
        playing = self.main_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        pos = self.cur_time()
        if playing and not self.pause_ctx:
            for p in sorted(self.playable_pauses(), key=lambda p: p.start):
                if p.id in self.done_pauses: continue
                if pos >= p.start:
                    # щойно пройшли (навіть якщо комп'ютер «задумався» довше за 0,4 с) — Pause не пропускаємо
                    prev = getattr(self, "_tick_pos", pos)
                    if pos - p.start < 0.4 or (prev <= p.start and pos - prev < 3.0):
                        self.start_pause(p); pos = p.start; break
                    self.done_pauses.add(p.id)
        self._tick_pos = pos
        busy = playing or (self.pause_ctx is not None and self._pause_running)
        sig = (round(pos * 25), self.selected_id, self.current_profile_id, len(self.project.placements), busy)
        if busy or sig != self._sig:
            self._sig = sig
            self.update_layers(pos, busy)
            if not self.timeline._scrubbing:
                out = self.cur_out_time()
                self.timeline.set_playhead(out); self.update_time_label(out)
        self._update_pause_badge()

    def start_pause(self, p, offset: float = 0.0, run: bool = True):
        """Відео стоїть на кадрі Pause, плашка йде з `offset` с. run=False — стоїть і плашка (seek без відтворення)."""
        self.main_player.pause(); self.main_player.setPosition(int(p.start * 1000))
        offset = max(0.0, min(offset, p.duration))
        self.pause_ctx = p; self.done_pauses.add(p.id)
        self._pause_off, self._pause_running = offset, run
        self.pause_clock.start()
        prof = self.profile_of(p.profile_id)
        layer = self.layer_for(p)
        layer.player.setPosition(int((getattr(prof, "trim_start", 0.0) + offset * (getattr(prof, "speed", 1.0) or 1.0)) * 1000))
        layer.last_local = -1.0
        if run:
            self.pause_timer.start(int((p.duration - offset) * 1000))

    def end_pause(self):
        if not self.pause_ctx: return
        p = self.pause_ctx; self.pause_ctx = None; self._pause_running = False; self._pause_off = 0.0
        lay = self.layers.get(p.profile_id)
        if lay: lay.hide()
        self.main_player.play()

    def stop_pause(self):
        self.pause_timer.stop()
        self._pause_running, self._pause_off = False, 0.0
        if self.pause_ctx:
            lay = self.layers.get(self.pause_ctx.profile_id)
            if lay: lay.hide()
            self.pause_ctx = None

    def layer_for(self, p) -> BannerLayer:
        lay = self.layers.get(p.profile_id)
        if lay is None:
            lay = self.layers[p.profile_id] = BannerLayer(self.editor_ctx, self.editor_bus, p.id)
        lay.pid = p.id
        prof = self.profile_of(p.profile_id)
        if prof:
            pp = self.proxies.path_for(prof.path, "banner")
            if pp is None: self.proxies.request(prof.path, "banner")
            lay.set_source(pp or prof.path)
        return lay

    def _output_shift_now(self, pauses) -> float:
        """Скільки секунд пауз уже «вставлено» до поточного моменту (як у готовому відео)."""
        shift = 0.0
        for q in pauses:
            if q is self.pause_ctx:
                shift += self._pause_local()
            elif q.id in self.done_pauses:
                shift += q.duration
        return shift

    def update_layers(self, pos, playing):
        items = list(self.project.placements)
        ghost_on = self._ghost_visible and self.selected_id is None and self.current_profile_id is not None and self.info
        if ghost_on: self.ghost.profile_id = self.current_profile_id; items.append(self.ghost)

        alive_profs = {p.profile_id for p in items if p.profile_id}
        for k in [k for k in self.layers if k not in alive_profs]:
            self.layers.pop(k).dispose()

        # Overlay живе у ВИХІДНОМУ часі (паузи зсувають його, як в експорті): local = out(now) - out(start)
        pauses = self.playable_pauses()
        pause_spans = [(q.start, q.duration) for q in pauses]
        out_now = pos + self._output_shift_now(pauses)

        best_by_prof = {}
        for p in items:
            prof = self.profile_of(p.profile_id)
            if not prof or not os.path.exists(prof.path): continue
            if p.mode == PAUSE:
                active = self.pause_ctx is p
                local = self._pause_local() if active else 0.0
                near = (not playing) and p.start <= pos < p.start + 0.05 and p.id not in self.done_pauses
            else:
                win_a, win_b = visible_window(output_time(p.start, pause_spans), p.duration)
                local = out_now - win_a; active = win_a <= out_now < win_b; near = False
            if p.id == GHOST: active, local = False, 0.0
            show = active or near or p.id == GHOST or (self._ghost_visible and p.id == self.selected_id)
            if not show: continue
            prio = 3 if active else 2 if near else 1 if p.id == self.selected_id else 0
            prev = best_by_prof.get(p.profile_id)
            if prev is None or prio > prev[0]:
                best_by_prof[p.profile_id] = (prio, p, prof, active, near, local)

        for prof_id, lay in list(self.layers.items()):
            if prof_id not in best_by_prof: lay.hide()

        import math
        scrim_op = 0.0; bg_zoom_scale = 1.0
        for _, p, prof, active, near, local in best_by_prof.values():
            lay = self.layer_for(p); r = p.resolved(prof); op = 1.0; y_off = 0.0
            if active:
                D = p.duration
                env = banner_envelope(D, r)          # та сама функція, що в core/exporter.py
                op = banner_opacity(env, local)
                y_off = banner_y_offset(env, local)
                dim_pct = int(r.get("bg_dim", 0) or 0)
                if dim_pct > 0:
                    scrim_op = max(scrim_op, (dim_pct / 100.0) * dim_factor(env, local))
                if p.mode == PAUSE and r.get("bg_zoom") and D > 0.05:
                    zp = float(r.get("bg_zoom_pct", 4.0) or 0.0)
                    if zp > 0.05:
                        bg_zoom_scale = max(bg_zoom_scale, 1.0 + (zp / 100.0) * math.sin(math.pi * max(0.0, min(1.0, local / D))))
            else:
                op = 0.55 if p.id in (self.selected_id, GHOST) and not near else 1.0
                if not playing and (near or p.id in (self.selected_id, GHOST)):
                    dim_pct = int(r.get("bg_dim", 0) or 0)
                    if dim_pct > 0:
                        scrim_op = max(scrim_op, dim_pct / 100.0)
            lay.show(op)
            if active and playing: lay.play(local, p.plays_audio, r["trim_start"], r["speed"])
            else: lay.seek_still(max(0.0, local) if active else 0.0, r["trim_start"], r["speed"])
            lay.apply_geometry(y_offset_frac=y_off)

        if not playing and scrim_op <= 0.005 and self.info:
            sel_pl = self.placement_by_id(self.selected_id) if self.selected_id else None
            sel_prof = self.profile_of(sel_pl.profile_id) if sel_pl else self.cur_profile()
            if sel_pl and sel_prof:
                scrim_op = max(scrim_op, int(sel_pl.resolved(sel_prof).get("bg_dim", 0) or 0) / 100.0)
            elif getattr(self, "_dim_preview_active", False) and sel_prof:
                scrim_op = max(scrim_op, int(getattr(sel_prof, "bg_dim", 0) or 0) / 100.0)
        if self.info:
            W, H = self.video_size()
            self.video_item.setTransformOriginPoint(W / 2.0, H / 2.0)
            self.video_item.setScale(bg_zoom_scale)
        if scrim_op > 0.005 and self.info:
            W, H = self.video_size()
            self.bg_scrim.setRect(0, 0, W, H)
            self.bg_scrim.setOpacity(scrim_op)
            self.bg_scrim.show()
        else:
            self.bg_scrim.hide()

    def toggle_safe_zone(self, on: bool):
        W, H = self.video_size()
        self.safe_zone.set_size(W, H)
        self.safe_zone.setVisible(on)
        self._save_state()

    def toggle_timeline(self, on: bool):
        self.tl_wrap.setVisible(on and not getattr(self, "_empty", False))   # без відео таймлайна немає
        self.btn_tl_toggle.setText("Таймлайн ▴" if on else "Таймлайн ▾")
        self._save_state() if hasattr(self, "k_fast") else None
        if on:
            QTimer.singleShot(0, lambda: self.timeline.fit(max(300, self.tl_scroll.viewport().width())))

    def _on_slider_released(self):
        self._slider_scrubbing = False
        if self.info:
            self.seek((self.seek_slider.value() / 1000.0) * self.out_duration(), throttle=False)


    def _request_strip(self, path):
        """Смуга кадрів для таймлайну — у фоні (один запуск ffmpeg, кешується)."""
        key = ("strip", path)
        if key in self._thumbs:
            self.timeline.set_strip(self._thumbs[key] or None); return
        if key in self._thumb_pending:
            return
        self._thumb_pending.add(key)
        def run():
            from core.thumbs import make_strip
            out = None
            try:
                out = make_strip(path)
            finally:
                self._thumb_sig.done.emit(key, out or "")
        bgpool.shared().submit(run, bgpool.URGENT)   # смуга відкритого відео — раніше за мініатюри черги

    def _update_pause_badge(self):
        """Значок «⏸ PAUSE · 1.8 / 4.0 с» поверх прев'ю, поки триває пауза з плашкою."""
        p = self.pause_ctx
        if not p:
            if self.pause_badge.isVisible(): self.pause_badge.hide()
            return
        local = self._pause_local()
        self.pause_badge.setText(f"PAUSE · {local:.1f} / {p.duration:.1f} с")
        self.pause_badge.adjustSize()
        if not self.pause_badge.isVisible():
            self.pause_badge.show(); self.pause_badge.raise_()

    def jump_placement(self, direction: int):
        """До попередньої / наступної плашки на таймлайні."""
        if not self.info or not self.project.placements: return
        t = self.cur_out_time()
        pauses = self.playable_pauses(); spans = [(q.start, q.duration) for q in pauses]
        wins = {q.id: w for q, w in zip(pauses, pause_windows(spans), strict=True)}
        starts = sorted({round(wins[p.id][0] if p.id in wins else output_time(p.start, spans), 3)
                         for p in self.project.placements})
        if direction > 0:
            nxt = [s for s in starts if s > t + 0.05]
            target = nxt[0] if nxt else None
        else:
            prv = [s for s in starts if s < t - 0.05]
            target = prv[-1] if prv else 0.0
        if target is not None:
            self.seek(max(0.0, target - (0.3 if direction > 0 else 0.0)))
