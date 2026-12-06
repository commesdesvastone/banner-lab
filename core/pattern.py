import random
from typing import cast
from .models import Placement, PatternTemplate, BannerProfile, PAUSE, placement_from_profile
from .timing import fit_before_tail, clamp_duration, first_pause_start


def auto_fill_profile(
    prof: BannerProfile,
    video_duration: float,
    mode: str | None = None,
    silence_points: list[float] | None = None,
    snap_radius: float = 1.5,
    max_duration: float | None = None,
) -> list[Placement]:
    """Автоматично розставляє плашку на всю довжину відео за налаштуваннями профілю.
    Якщо передано silence_points (паузи мовлення) і snap_radius > 0, підтягує час появи до найближчої паузи.
    max_duration — довжина кліпу плашки (core.timing.clip_play_length): поява не довша, без зациклення.
    Pause має закінчитись до останніх timing.tail_guard() секунд (Налаштування → Плашки) відео; Overlay — лише якщо
    доіграє до кінця відео. Коротке відео: якщо перша Pause не встигає до хвоста, вона зсувається раніше
    (timing.first_pause_start) — хоча б одна поява; якщо хвіст не лишає місця, одна Pause з м'яким хвостом. Появи не накладаються: наступна — не раніше кінця попередньої + «пауза між».
    """
    if video_duration <= 0.2:
        return []
    m = cast(str, mode or getattr(prof, "auto_mode", PAUSE))
    dur_base = clamp_duration(max(0.2, float(prof.default_duration)), max_duration)
    g_min = max(0.5, float(getattr(prof, "auto_gap_min", 10.0)))
    g_max = max(g_min, float(getattr(prof, "auto_gap_max", 15.0)))
    cur = max(0.0, float(getattr(prof, "auto_start", 5.0)))

    out: list[Placement] = []
    while cur < video_duration - 0.25:
        t_use = cur
        # розумна пауза лише ВІДСУВАЄ появу пізніше (до найближчої паузи мовлення), ніколи не раніше:
        # інакше наступна поява налазила на попередню й проміжок «пауза між» зменшувався
        if silence_points and snap_radius > 0 and cur > 0.3:
            cands = [sp for sp in silence_points if cur - 1e-6 <= sp <= cur + snap_radius]
            if cands:
                t_use = min(cands)

        fitted = fit_before_tail(t_use, dur_base, m, video_duration)
        if fitted is None and not out and m == PAUSE:
            # «хоча б одна плашка»: коротке відео — перша Pause раніше, щоб закінчилась до захисного хвоста
            early = first_pause_start(t_use, dur_base, video_duration)
            if early is not None:
                t_use, fitted = early, dur_base
        if fitted is None:
            break                       # далі лише захисний хвіст відео
        dur = fitted
        # позиція, розмір і ефекти — з останнього використання профілю (BannerProfile.last_used)
        out.append(placement_from_profile(prof, round(t_use, 2), round(dur, 2), m))
        gap = random.uniform(g_min, g_max) if g_max > g_min else g_min
        # «пауза між плашками» — від КІНЦЯ попередньої появи (як видно на таймлайні) і для Pause, і для Overlay
        cur = t_use + dur + gap
    return out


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
        cur += max(step_s, dur) if t.mode == PAUSE else max(step_s, dur + 0.5)   # Pause не накладаються
    return out
