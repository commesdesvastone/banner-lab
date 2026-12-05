"""Пакетний експорт: кожне відео отримує свої появи; на GPU — кілька відео паралельно."""
from __future__ import annotations
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from .models import Project, PAUSE
from .probe import probe, find_speech_pauses
from .pattern import auto_fill_profile
from .timing import clip_play_length
from .exporter import export_one, detect_best_encoder
from .applog import get_logger

_log = get_logger(__name__)


def safe_filename(name: str, fallback: str = "video") -> str:
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip().strip(". ")
    return n[:80].rstrip(". ") or fallback


def unique_out_path(folder: str, base: str, used: set) -> str:
    n, cand = 1, base
    while True:
        path = os.path.join(folder, cand + ".mp4")
        key = os.path.normcase(os.path.abspath(path))
        if key not in used and not os.path.exists(path):
            used.add(key)
            return path
        n += 1
        cand = f"{base}_{n}"


def default_workers() -> int:
    """GPU-кодер тягне 2 потоки без втрати якості; libx264 і так займає всі ядра."""
    try:
        label = detect_best_encoder()[1]
    except Exception:
        label = ""
    return 2 if label.startswith("GPU") else 1


def render_name(template: str, video_path: str, profile_names: list, index: int) -> str:
    """Шаблон назви: {video} — назва відео, {profile} — профілі через «+», {n} — номер у пачці."""
    stem = Path(video_path).stem
    prof = "+".join(profile_names) if profile_names else ""
    t = (template or "{profile}").strip()
    if "{profile}" in t and not prof:
        t = t.replace("{profile}", "banners")
    name = t.replace("{video}", stem).replace("{profile}", prof).replace("{n}", str(index + 1))
    return safe_filename(name, stem + "_banners")


def will_autofill(f, saved_map, used_profs, keep_empty=frozenset()) -> bool:
    """Чи розставить експорт плашки на цьому відео сам: власних появ немає, користувач його не очищав
    (keep_empty — відео, з яких плашки видалили: вони йдуть без плашок) і є профіль для автозаповнення."""
    return not saved_map.get(f) and f not in keep_empty and bool(used_profs)


def files_without_banners(files, saved_map, used_profs, keep_empty=frozenset()) -> list:
    """Відео, які буде експортовано без жодної плашки (для попередження перед експортом)."""
    return [f for f in files if not saved_map.get(f) and not will_autofill(f, saved_map, used_profs, keep_empty)]


def plan_jobs(files, saved_map, used_profs, profs, folder, name_template: str = "{profile}", keep_empty=frozenset()):
    """Список (src, out, project, info). Імена файлів визначаються тут, послідовно, щоб не було колізій.
    keep_empty — відео, з яких користувач видалив плашки: експортуються без плашок (без автозаповнення)."""
    used_names: set = set()
    jobs: list = []
    for f in files:
        info = probe(f)
        if saved_map.get(f):
            pls = saved_map[f]
        elif f in keep_empty:
            pls = []
        else:
            pls, spts = [], None
            for up in used_profs:
                if spts is None:
                    spts = find_speech_pauses(f)
                pls.extend(auto_fill_profile(up, info.duration, getattr(up, "auto_mode", PAUSE),
                                             silence_points=spts, snap_radius=1.5,
                                             max_duration=_clip_len(up)))
        pnames = [profs[pid].name for pid in dict.fromkeys(p.profile_id for p in pls) if pid in profs]
        base = render_name(name_template, f, pnames, len(jobs))
        jobs.append((f, unique_out_path(folder, base, used_names), Project(video_path=f, placements=pls), info))
    return jobs


def _clip_len(prof) -> float | None:
    try:
        raw = probe(prof.path).duration
    except Exception:
        return None
    return clip_play_length(raw, prof.trim_start, prof.trim_end, prof.speed)


def run_batch(jobs, profs, progress, cancel: threading.Event, workers: int | None = None,
              item_cb=None, draft: bool = False, loudness: bool = False):
    """progress(fraction, message); item_cb(index, fraction, state) — state: 'work' | 'done' | 'error: ...'.
    Кидає RuntimeError із переліком невдалих файлів наприкінці."""
    workers = max(1, workers or default_workers())
    n = len(jobs)
    frac = [0.0] * n
    lock = threading.Lock()
    done = [0]

    def report(i, v, name):
        with lock:
            frac[i] = v
            total = sum(frac) / n
        progress(total, f"Експорт [{done[0]}/{n} готово] · {name}")
        if item_cb:
            item_cb(i, v, "work")

    def one(i, job):
        src, out, pr, info = job
        if cancel.is_set():
            raise RuntimeError("скасовано")
        name = Path(src).name
        label = export_one(pr, profs, info, out, lambda v: report(i, v, name), cancel, draft=draft, loudness=loudness)
        with lock:
            done[0] += 1
        report(i, 1.0, name)
        if item_cb:
            item_cb(i, 1.0, "done: " + label)

    errors = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(one, i, j): (i, j) for i, j in enumerate(jobs)}
        for fu in as_completed(futs):
            try:
                fu.result()
            except Exception as e:
                if cancel.is_set():
                    raise RuntimeError("скасовано") from None
                errors.append(f"{Path(futs[fu][1][0]).name}: {str(e)[-200:]}")
                _log.error("Пакет: %s не експортовано", Path(futs[fu][1][0]).name, exc_info=True)
                if item_cb:
                    item_cb(futs[fu][0], 0.0, "error: " + str(e)[-160:])
    if errors:
        raise RuntimeError(f"Не вдалося експортувати {len(errors)} з {n}:\n" + "\n".join(errors))
