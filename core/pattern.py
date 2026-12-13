from typing import cast
from .models import Placement, PatternTemplate, BannerProfile, PAUSE, placement_from_profile
from .timing import (clamp_duration, first_pause_start, fit_before_tail, min_out_gap, output_duration, output_time,
                     overlay_worth, pause_spacing_ok, pause_video_min, source_at)


def auto_fill_profile(
    prof: BannerProfile,
    video_duration: float,
    mode: str | None = None,
    silence_points: list[float] | None = None,
    snap_radius: float = 1.5,
    max_duration: float | None = None,
    busy: list[tuple[float, float]] | None = None,
) -> list[Placement]:
    """Автоматично розставляє плашку на всю довжину відео за таймінгами профілю:
    auto_start, auto_start + auto_interval, auto_start + 2·auto_interval, … (від початку до початку, без випадковості).
    Таймінги — у часі ГОТОВОГО ролика, тобто секунди на лінійці таймлайна: Pause подовжує ролик, тому
    Placement.start (час джерела) рахуємо через timing.source_at.

    Таймінг, на якому попередня поява ще триває або після Pause ще не минуло timing.pause_video_min() секунд відео,
    пропускається — сітка не зсувається. silence_points (паузи мовлення) і snap_radius > 0: поява може стати
    пізніше таймінгу, до snap_radius секунд; наступні таймінги від цього не «пливуть».
    max_duration — довжина кліпу плашки (core.timing.clip_play_length): поява не довша, без зациклення.
    Overlay ставиться до самого кінця відео, останній обрізається кінцем відео; якщо програлось би менше
    третини плашки (timing.overlay_worth), його не ставимо.
    Pause закінчується до захисного хвоста timing.tail_guard(), і після неї йде щонайменше pause_video_min() секунд.
    Виняток — перша: «хоча б одна плашка» на короткому відео (timing.first_pause_start).
    busy — (start, duration) Pause інших плашок, що вже стоять на відео (час джерела): між ними й новими Pause
    той самий мінімум, а таймінги враховують, що вони теж подовжують ролик.
    """
    if video_duration <= 0.2:
        return []
    m = cast(str, mode or getattr(prof, "auto_mode", PAUSE))
    dur_base = clamp_duration(max(0.2, float(prof.default_duration)), max_duration)
    step = max(0.5, float(prof.auto_interval))
    first = max(0.0, float(prof.auto_start))
    need = min_out_gap(dur_base, m)
    pauses = list(busy or [])               # усі Pause на відео: інших плашок і вже поставлені тут

    out: list[Placement] = []
    prev_slot = prev_out = -1e9
    i = -1
    while True:
        i += 1
        slot = first + i * step
        if slot >= output_duration(video_duration, pauses):
            break
        if slot - prev_slot < need - 1e-6:
            continue                    # попередня ще триває / після Pause замало відео — наступний таймінг
        # попередня могла стати пізніше свого таймінгу (розумна пауза): мінімум рахуємо від її справжнього часу
        out_t = max(slot, prev_out + need)
        src, inside, _ = source_at(out_t, pauses)
        if inside is not None:
            continue                    # у цей час стоїть Pause іншої плашки
        if silence_points and snap_radius > 0 and slot > 0.3:
            cands = [sp for sp in silence_points if src - 1e-6 <= sp <= src + slot + snap_radius - out_t]
            if cands:
                src = min(cands)
        src = round(src, 2)

        if m == PAUSE and i == 0:
            early = first_pause_start(src, dur_base, video_duration)
            fitted = None if early is None else dur_base
            src = src if early is None else early
        elif m == PAUSE and video_duration - src < pause_video_min() - 1e-6:
            fitted = None
        else:
            fitted = fit_before_tail(src, dur_base, m, video_duration)
        if fitted is None or (m != PAUSE and not overlay_worth(fitted, dur_base)):
            break                       # далі лише кінець відео
        if m == PAUSE and not pause_spacing_ok(src, fitted, pauses):
            continue                    # поруч Pause іншої плашки
        # позиція, розмір і ефекти — з останнього використання профілю (BannerProfile.last_used)
        out.append(placement_from_profile(prof, src, round(fitted, 2), m))
        prev_slot, prev_out = slot, output_time(src, pauses)
        if m == PAUSE:
            pauses.append((src, round(fitted, 2)))
    return out


def output_starts(pls: list[Placement], busy: list[tuple[float, float]] | None = None) -> list[float]:
    """Початки появ у часі готового ролика (секунди на лінійці таймлайна). busy — Pause, яких немає в pls."""
    spans = list(busy or []) + [(p.start, p.duration) for p in pls if p.mode == PAUSE]
    return [round(output_time(p.start, spans) - (p.duration if p.mode == PAUSE else 0.0), 2) for p in pls]


def planned_times(prof: BannerProfile, video_duration: float, max_duration: float | None = None,
                  busy: list[tuple[float, float]] | None = None) -> str:
    """Підпис під налаштуваннями: «Появи: 5, 15, 25 с (усього 3)» — секунди на таймлайні (готовий ролик)."""
    ts = output_starts(auto_fill_profile(prof, video_duration, max_duration=max_duration, busy=busy), busy)
    if not ts:
        return "На цьому відео немає місця з такими таймінгами"
    shown = ", ".join(f"{t:g}" for t in ts[:8]) + (" …" if len(ts) > 8 else "")
    return f"Появи: {shown} с (усього {len(ts)})"


def generate(t: PatternTemplate, video_duration: float) -> list[Placement]:
    """Автошаблон: розставляє банери до кінця відео (у секундах або у % від тривалості)."""
    out: list[Placement] = []
    i = 0
    if not t.profile_ids or t.interval <= 0 or video_duration <= 0.1:
        return out

    if getattr(t, "timing_mode", "seconds") == "percent":
        start_s = video_duration * max(0.0, min(99.0, t.start)) / 100.0
        step_s = video_duration * max(0.5, t.interval) / 100.0
    else:
        start_s = max(0.0, t.start)
        step_s = max(0.1, t.interval)

    limit = max(0.1, video_duration - max(0.0, getattr(t, "end_margin", 0.0)))
    cur = start_s
    while cur < limit - 0.05:
        dur = t.duration
        if getattr(t, "clamp_to_end", True) and t.mode != PAUSE and cur + dur > limit:
            dur = round(limit - cur, 2)
            if dur < 0.25:
                break
        fitted = fit_before_tail(cur, dur, t.mode, video_duration)
        if fitted is None:
            break                       # захисний хвіст відео
        dur = fitted
        out.append(Placement(
            profile_id=t.profile_ids[i % len(t.profile_ids)],
            mode=t.mode,
            start=round(cur, 3),
            duration=dur,
            fade_in=t.fade_in or None,
            fade_out=t.fade_out or None,
        ))
        i += 1
        cur += max(step_s, dur, pause_video_min()) if t.mode == PAUSE else max(step_s, dur + 0.5)   # Pause не накладаються
    return out
