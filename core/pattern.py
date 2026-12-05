import random
from typing import cast
from .models import Placement, PatternTemplate, BannerProfile, PAUSE


def auto_fill_profile(
    prof: BannerProfile,
    video_duration: float,
    mode: str | None = None,
    silence_points: list[float] | None = None,
    snap_radius: float = 1.5,
    scene_cuts: list[float] | None = None,
) -> list[Placement]:
    """Автоматично розставляє плашку на всю довжину відео за налаштуваннями профілю.
    Якщо передано silence_points (паузи мовлення) і snap_radius > 0, підтягує час появи до найближчої паузи.
    """
    if video_duration <= 0.2:
        return []
    m = cast(str, mode or getattr(prof, "auto_mode", PAUSE))
    dur_base = max(0.2, float(prof.default_duration))
    g_min = max(0.5, float(getattr(prof, "auto_gap_min", 10.0)))
    g_max = max(g_min, float(getattr(prof, "auto_gap_max", 15.0)))
    cur = max(0.0, float(getattr(prof, "auto_start", 5.0)))

    out = []
    prev_t = -1.0
    while cur < video_duration - 0.25:
        t_use = cur
        if (silence_points or scene_cuts) and snap_radius > 0 and cur > 0.3:
            cands = [sp for sp in (silence_points or []) if abs(sp - cur) <= snap_radius and sp > prev_t + 0.5]
            cuts = [c for c in (scene_cuts or []) if abs(c - cur) <= snap_radius and c > prev_t + 0.5]
            if cands:
                # пауза в мовленні поруч зі склейкою — найприродніше місце для плашки
                near_cut = lambda sp: any(abs(sp - c) <= 0.5 for c in (scene_cuts or []))
                t_use = min(cands, key=lambda sp: abs(sp - cur) - (snap_radius if near_cut(sp) else 0.0))
            elif cuts:
                t_use = min(cuts, key=lambda c: abs(c - cur))

        dur = dur_base
        if m != PAUSE and t_use + dur > video_duration:
            dur = round(video_duration - t_use, 2)
            if dur < 0.25:
                break
        out.append(Placement(
            profile_id=prof.id,
            mode=m,
            start=round(t_use, 2),
            duration=round(dur, 2),
        ))
        prev_t = t_use
        gap = random.uniform(g_min, g_max) if g_max > g_min else g_min
        cur = t_use + (gap if m == PAUSE else (dur + gap))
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
        out.append(Placement(
            profile_id=t.profile_ids[i % len(t.profile_ids)],
            mode=t.mode,
            start=round(cur, 3),
            duration=dur,
            fade_in=t.fade_in or None,
            fade_out=t.fade_out or None,
        ))
        i += 1
        cur += step_s if t.mode == PAUSE else max(step_s, dur + 0.5)
    return out
