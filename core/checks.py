"""Перевірка проєкту перед експортом: плашка під кнопками TikTok/Reels, за краєм кадру, тривалість тощо.
Повертає список попереджень (рядки українською). Нічого не блокує — лише підказує."""
from __future__ import annotations
import os
from .models import Project, PAUSE
from .probe import MediaInfo, probe
from .bbox import content_bbox

# Зони інтерфейсу коротких відео (частки кадру 9:16) — ті самі, що на сітці Safe-zone у прев'ю
UI_ZONES = {
    "верхня панель": (0.0, 0.0, 1.0, 0.11),
    "підпис і кнопки знизу": (0.0, 0.79, 1.0, 1.0),
    "кнопки праворуч (лайк, коментар…)": (0.84, 0.45, 1.0, 0.79),
}
SHORTS_MAX = 180.0       # YouTube Shorts — до 3 хв


def _tc(t: float) -> str:
    m = int(t // 60); return f"{m:02d}:{t - m * 60:04.1f}"


def _overlap(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1]); x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def visible_rect(pl, prof, src: MediaInfo):
    """Прямокутник ВИДИМОЇ частини плашки в частках кадру (x0, y0, x1, y1) або None."""
    try:
        b = probe(prof.path)
    except Exception:
        return None
    if not b.width or not src.width or not src.height:
        return None
    r = pl.resolved(prof)
    w = r["scale"]; h = w * src.width * b.height / b.width / src.height
    x0, y0 = r["cx"] - w / 2, r["cy"] - h / 2
    bb = None
    if abs(r["rotation"]) <= 0.01:
        bb = content_bbox(prof.path, b.width, b.height, prof.key_enabled, prof.key_color, prof.intensity, prof.shadows,
                          span=min(b.duration or 6.0, 10.0))
    if bb:
        fx, fy = w / b.width, h / b.height
        return (x0 + bb[0] * fx, y0 + bb[1] * fy, x0 + (bb[0] + bb[2]) * fx, y0 + (bb[1] + bb[3]) * fy)
    return (x0, y0, x0 + w, y0 + h)


def check_project(project: Project, profiles: dict, src: MediaInfo) -> list[str]:
    out: list[str] = []
    pls = [p for p in project.placements if profiles.get(p.profile_id)]
    if not pls:
        return out
    vertical = src.height > src.width
    zone_hits: dict[tuple, list[float]] = {}
    edge_hits: dict[str, list[float]] = {}
    for p in pls:
        prof = profiles[p.profile_id]
        if not os.path.exists(prof.path):
            out.append(f"Файл плашки «{prof.name}» не знайдено: {prof.path}")
            continue
        if p.start >= src.duration - 0.05:
            out.append(f"Плашка «{prof.name}» на {_tc(p.start)} стоїть після кінця відео — її не буде видно.")
            continue
        rect = visible_rect(p, prof, src)
        if not rect:
            continue
        area = max(1e-6, (rect[2] - rect[0]) * (rect[3] - rect[1]))
        if vertical:
            for zname, z in UI_ZONES.items():
                if _overlap(rect, z) / area > 0.15:
                    zone_hits.setdefault((prof.name, zname), []).append(p.start)
        if rect[0] < -0.02 or rect[1] < -0.02 or rect[2] > 1.02 or rect[3] > 1.02:
            edge_hits.setdefault(prof.name, []).append(p.start)
    for (pname, zname), ts in zone_hits.items():
        out.append(f"«{pname}» заходить під {zname} ({len(ts)}×, напр. {_tc(ts[0])}) — у застосунку її можуть перекрити.")
    for pname, ts in edge_hits.items():
        out.append(f"«{pname}» виходить за край кадру ({len(ts)}×, напр. {_tc(ts[0])}) — частину буде обрізано.")
    total = src.duration + sum(p.duration for p in pls if p.mode == PAUSE and p.start < src.duration)
    if vertical and total > SHORTS_MAX:
        out.append(f"Готове відео триватиме {_tc(total)} — довше 3 хв, YouTube не прийме його як Short.")
    return out
